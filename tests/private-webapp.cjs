/* End-to-end acceptance of the portable browser app and real Workbench output. */
const assert = require('node:assert/strict');
const {spawn, execFileSync} = require('node:child_process');
const {copyFileSync, mkdtempSync, readFileSync, rmSync, writeFileSync} = require('node:fs');
const {tmpdir} = require('node:os');
const {resolve, join} = require('node:path');
const {chromium} = require('playwright');

const project = resolve(__dirname, '..');
const example = name => join(project, 'examples', name);
const trial = mkdtempSync(join(tmpdir(), 'private-workbench-browser-'));
const python = process.env.COST_ANALYZER_TEST_PYTHON || 'python3';
const wait = (page, locator, text) => page.waitForFunction(([selector, value]) =>
  document.querySelector(selector)?.textContent.includes(value), [locator, text], {timeout: 65000});

// Compare the entire download against the expected projection of a real CLI summary.
function expectedUsage({hours, missing, monthly}) {
  return {
    format: 'workbench-usage-v1',
    hours: hours.map(({cpc, hour, complete, lpar_means, product_means, active_product_lpars = {}, product_exclusions = {}}) => ({
      cpc, hour, complete, lpar_means, product_means, active_product_lpars,
      product_exclusions: Object.fromEntries(Object.entries(product_exclusions).map(([name, decision]) => {
        const {status, eligible_lpars, withheld_active_lpars, raw_product_msu} = decision;
        return [name, {status, eligible_lpars, withheld_active_lpars, raw_product_msu}];
      }))
    })),
    missing: missing.map(({cpc, lpar}) => ({cpc, lpar})),
    monthly: monthly.map(({usage, usage_period, period_start, period_end_exclusive, expected_hours, rows}) => ({
      usage, usage_period, period_start, period_end_exclusive, expected_hours,
      rows: rows.map(({cpc, product, observed, excluded = 0, outside_model, levels}) =>
        ({cpc, product, observed, excluded, outside_model, levels: levels.slice(0, 1)}))
    }))
  };
}

(async () => {
  let browser, server;
  try {
    const bundle = join(trial, 'portable.zip');
    execFileSync(python, ['webapp/build.py', '--mode', 'bundle', '--out', bundle], {cwd: project});
    execFileSync(python, ['-m', 'zipfile', '-e', bundle, trial]);
    const launcher = join(trial, 'Cost-Analyzer-Workbench', 'start.py');
    server = spawn(python, [launcher, '--port', '0', '--no-browser'], {cwd: trial});
    const {url, code} = await new Promise((done, reject) => {
      let output = '';
      const timer = setTimeout(() => reject(new Error('Portable launcher did not start')), 12000);
      server.stdout.on('data', bytes => {
        output += bytes;
        const match = output.match(/http:\/\/127\.0\.0\.1:\d+[\r\n]+Access code: ([^\s]+)/);
        if (match) { clearTimeout(timer); done({url: match[0].split(/[\r\n]/)[0], code: match[1]}); }
      });
      server.on('error', error => { clearTimeout(timer); reject(error); });
    });

    browser = await chromium.launch({executablePath: process.env.COST_ANALYZER_TEST_BROWSER,
      headless: true, args: ['--no-proxy-server']});
    const page = await browser.newPage({viewport: {width: 1440, height: 960}, acceptDownloads: true});
    const requests = [], uncaught = [];
    page.on('request', request => requests.push([request.method(), request.url()]));
    page.on('pageerror', error => uncaught.push(error.message));
    await page.goto(url + '/');
    assert.equal(page.url(), url + '/login');
    assert.equal((await page.request.get(url + '/runtime-assets/pyodide.asm.wasm')).status(), 401);
    await page.getByLabel('Access code').fill(code);
    await page.getByRole('button', {name: 'Sign in'}).click();
    await page.locator('#studio [data-act="workbench"]').click();
    await wait(page, '#contributors', '155 = 100 + 55 MSU');
    const change = page.locator('#change-summary');
    const dayChange = page.locator('#day-change-summary');
    const hourlyCsv = async () => {
      const toggle = page.locator('#hour-values summary');
      await toggle.press('Enter');
      const button = page.getByRole('button', {name: 'Download hourly CSV'});
      const [file] = await Promise.all([page.waitForEvent('download'), button.press('Enter')]);
      assert.equal(file.suggestedFilename(), 'workbench-hourly.csv');
      const raw = readFileSync(await file.path(), 'utf8');
      assert.doesNotMatch(raw, /[;|"\t=+@]|DEMO-DECLARED|contract|tariff|rate|price|currency|charge/i);
      const lines = raw.split('\r\n');
      assert.equal(lines.pop(), '');
      assert.equal(lines.shift(), 'usage_month,usage_period,cpc,product,lpar,site_local_hour,msu,evidence_status');
      const rows = lines.map(line => line.split(','));
      assert.ok(rows.every(row => row.length === 8));
      await toggle.press('Enter');
      return rows;
    };
    const checkChange = async () => {
      const original = await page.locator("#scope").inputValue();
      await page.locator("#scope").selectOption({label: "Whole CPC"});
      const csv = await hourlyCsv();
      assert.equal(csv.length, 744);
      assert.ok(csv.every(row => row.slice(0, 5).join(',') === '2025-01,calendar,CPC-A,,'));
      assert.equal(csv.filter(row => !row[6] && row[7] === 'Outside model').length, 740);
      assert.deepEqual(csv.filter(row => row[7] === 'Observed').map(row => row[6]), ['135', '145', '155', '145']);
      const toggle = page.locator('#change-panel summary');
      if (!await change.isVisible()) await toggle.press('Enter');
      assert.match(await change.innerText(), /CPC-A.*09:00 · 145 MSU → 2025-01-10 10:00 · 155 MSU · Change \+10 MSU/);
      assert.deepEqual(await page.locator('#change-table td').allTextContents(),
        ['DEMOA1', '85', '100', '+15', 'DEMOA2', '60', '55', '-5']);
      await page.locator('#hour').selectOption('2025-01-10T08:00:00');
      assert.match(await change.innerText(), /No comparison/);
      assert.equal(await page.locator('#change-table td').count(), 0);
      await page.locator('#hour').selectOption('2025-01-10T10:00:00');
      await toggle.press('Enter');
      await page.locator("#scope").selectOption(original);
    };
    await checkChange();
    const minimum = page.getByLabel('Minimum MSU (inclusive)');
    const runs = page.locator('#threshold-results tbody tr');
    const rankedDays = page.locator('#threshold-days tbody tr');
    const dayCounts = () => rankedDays.evaluateAll(rows => rows.map(row => [...row.cells].slice(0, 3).map(cell => cell.textContent)));
    const search = async value => {
      if (!await minimum.isVisible()) await page.locator('#threshold-panel summary').click();
      await minimum.fill(value);
      return runs.evaluateAll(rows => rows.map(row => [...row.cells].slice(0, 3).map(cell => cell.textContent)));
    };
    assert.equal(await minimum.inputValue(), '');
    assert.deepEqual(await search('155'), [['2025-01-10 10:00', '2025-01-10 10:00', '1']]);
    assert.deepEqual(await search('-1'), []);
    assert.equal(await rankedDays.count(), 0);
    assert.match(await page.locator('#threshold-status').innerText(), /nonnegative/);
    await search('155');
    const picker = page.locator('#peak-hour');
    const peakTimes = () => picker.locator('option:enabled').evaluateAll(options => options.map(item => item.value));
    const selectedDot = () => page.locator('#capacity-chart [aria-pressed="true"]').getAttribute('data-hour');
    const second = page.locator('#second-hour');
    const secondTimes = () => second.locator('option:enabled').evaluateAll(options => options.map(item => item.value));
    const inspect = name => page.locator('#contributors').getByRole('button', {name: 'Products for ' + name, exact: true}).press('Enter');
    const membership = name => page.locator('#lpar-products tr').filter({has: page.getByRole('button', {name, exact: true})});
    const openPoints = () => page.locator('#investigations summary').click();
    const savePoint = () => page.locator('#save-point').press('Enter');
    const saved = page.locator('#saved-points');
    const checkSecond = async () => {
      const scope = label => page.locator('#scope').selectOption({label});
      const local = h => '2025-01-10T' + h + ':00:00';
      await scope('Whole CPC');
      assert.deepEqual(await secondTimes(), [local('09'), local('11')]);
      assert.match(await page.locator('#second-count').innerText(), /145 MSU/);
      await second.press('Home');
      assert.equal(await page.locator('#hour').inputValue(), local('09'));
      assert.ok(await page.locator('#contributors-title:focus').count());
      assert.match(await page.locator('#contributors').innerText(), /145 = 85 \+ 60 MSU/);
      await second.selectOption(local('11'));
      assert.equal(await selectedDot(), local('11'));
      assert.match(await page.locator('#contributors').innerText(), /145 = 80 \+ 65 MSU/);
      await scope('DEMO-REGISTERED');
      assert.deepEqual(await secondTimes(), [local('11')]);
      assert.equal(await second.inputValue(), local('11'));
      assert.equal(await picker.inputValue(), '');
      assert.ok(await page.locator('#peak-pair').isHidden());
      await openPoints();
      await savePoint();
      await picker.selectOption(local('10'));
      assert.equal(await second.inputValue(), '');
      await page.locator('#cpc').selectOption('CPC-B');
      await scope('DEMO-DECLARED');
      assert.equal((await peakTimes()).length, 4);
      assert.ok(await second.isHidden());
      assert.match(await page.locator('#second-note').innerText(), /No second distinct/);
      await saved.getByRole('button', {name: /^Restore .*DEMO-REGISTERED/}).press('Enter');
      assert.equal(await page.locator('#cpc').inputValue(), 'CPC-A');
      assert.equal(await page.locator('#scope option:checked').innerText(), 'DEMO-REGISTERED');
      assert.equal(await second.inputValue(), local('11'));
      assert.equal(await picker.inputValue(), '');
      assert.ok(await page.locator('#peak-pair').isHidden());
      await openPoints();
      await picker.selectOption(local('10'));
      await inspect('DEMOA1');
      for (const product of ['DEMO-REGISTERED', 'DEMO-DECLARED']) {
        assert.deepEqual(await membership(product).locator('td').allTextContents(), [product, '100', 'Included']);
      }
      await page.locator('#lpar').selectOption('DEMOA2');
      assert.equal(await page.locator('#lpar-products').textContent(), '');
      await inspect('DEMOA2');
      assert.ok(await page.locator('#lpar-products h3:focus').count());
      assert.deepEqual(await membership('DEMO-REGISTERED').locator('td').allTextContents(), ['DEMO-REGISTERED', '55', 'Included']);
      assert.deepEqual(await membership('DEMO-DECLARED').locator('td').allTextContents(), ['DEMO-DECLARED', '—', 'Outside this product scope']);
      await membership('DEMO-DECLARED').getByRole('button').press('Enter');
      assert.ok(await page.locator('#contributors-title:focus').count());
      assert.equal(await page.locator('#lpar').inputValue(), '');
      assert.equal(await page.locator('#hour').inputValue(), local('10'));
      assert.match(await page.locator('#contributor-time').innerText(), /DEMO-DECLARED · 100 MSU/);
      await scope('DEMO-REGISTERED');
    };
    const productRow = name => page.locator('#product-breakdown tr').filter({has: page.getByRole('button', {name, exact: true})});
    assert.deepEqual(await productRow('DEMO-REGISTERED').locator('td').allTextContents(), ['DEMO-REGISTERED', '155', '155', 'Observed']);
    assert.deepEqual(await productRow('DEMO-DECLARED').locator('td').allTextContents(), ['DEMO-DECLARED', '100', '100', 'Observed']);
    assert.match(await page.locator('#stats').innerText(), /4 \/ 744/);
    assert.equal(await page.locator('#month').inputValue(), '2025-01');
    assert.equal(await page.locator('#cpc').inputValue(), 'CPC-A');
    assert.equal(await page.locator('#scope option:checked').textContent(), 'DEMO-REGISTERED');
    if (process.env.COST_ANALYZER_DESKTOP_SCREENSHOT) await page.screenshot({path: process.env.COST_ANALYZER_DESKTOP_SCREENSHOT});
    await page.setViewportSize({width: 390, height: 844});
    const reportsBox = await page.getByRole('button', {name: 'Reports & export'}).boundingBox();
    assert.ok(reportsBox.x + reportsBox.width <= 390, 'All mobile navigation must fit on screen');
    if (process.env.COST_ANALYZER_MOBILE_SCREENSHOT) await page.screenshot({path: process.env.COST_ANALYZER_MOBILE_SCREENSHOT});
    const bottomRow = await productRow('DEMO-DECLARED').boundingBox();
    assert.ok(bottomRow.y + bottomRow.height <= 844, `Both product results must appear on the first mobile screen, got ${bottomRow.y + bottomRow.height}`);
    await page.setViewportSize({width: 1440, height: 960});
    await checkSecond();
    await page.locator('#lpar').selectOption('DEMOA2');
    assert.deepEqual(await secondTimes(), []);
    assert.equal(await runs.count(), 0);
    assert.ok(await picker.isHidden());
    assert.deepEqual(await peakTimes(), []);
    assert.match(await page.locator('#contributors').innerText(), /55 MSU/);
    await page.locator('#hour').selectOption('2025-01-10T11:00:00');
    assert.match(await page.locator('#contributors').innerText(), /65 MSU/);
    await page.locator('#lpar').selectOption('');
    await page.locator('#capacity-chart [data-hour="2025-01-10T09:00:00"]').focus();
    await page.keyboard.press('Enter');
    assert.equal(await page.locator('#hour').inputValue(), '2025-01-10T09:00:00');
    assert.match(await page.locator('#contributors').innerText(), /85 MSU/);
    assert.equal(await picker.inputValue(), '');
    await picker.selectOption('2025-01-10T10:00:00');
    assert.equal(await selectedDot(), '2025-01-10T10:00:00');
    assert.equal(await productRow('DEMO-REGISTERED').locator('.product-reading').innerText(), '155');
    await page.locator('#cpc').selectOption('CPC-B');
    assert.match(await page.locator('#stats').innerText(), /85 MSU/);
    assert.deepEqual(await productRow('DEMO-DECLARED').locator('td').allTextContents(), ['DEMO-DECLARED', '0', '0', 'Known inactive']);
    await page.getByRole('button', {name: /View product costs/}).click();
    assert.equal(await page.locator('#product-cost-title').evaluate(element => element === document.activeElement), true);
    assert.match(await page.locator('#product-cost-note').innerText(), /January 2025 · CPC-B.*mvm-model\.json/);
    await page.getByRole('button', {name: /View supplied billing by product/}).click();
    assert.equal(await page.locator('#itemized-cost-title').evaluate(element => element === document.activeElement), true);
    assert.match(await page.locator('#itemized-cost-note').innerText(), /Synthetic billing example.*demo-contract-product-costs\.csv/);
    assert.match(await page.locator('#itemized-cost-table').innerText(), /DEMO-DB\s+Supplied actual\s+50 DEMO.*DEMO-OS\s+Supplied actual\s+25 DEMO/s);
    assert.match(await page.locator('#contract-table').innerText(), /75 DEMO.*Actual/s);
    await page.locator('#cost-chart [data-month="2025-04"]').click();
    assert.match(await page.locator('#contract-table').innerText(), /80 DEMO.*Supplied projection/s);
    await page.getByRole('button', {name: 'Reports & export'}).click();
    const frame = page.frameLocator('#report-frame');
    await frame.getByRole('heading', {name: 'Capacity overview'}).waitFor();
    await frame.getByRole('link', {name: /Contract and consumption/}).click();
    await frame.getByRole('heading', {name: /Contract and consumption/}).waitFor();
    const download = (await Promise.all([page.waitForEvent('download'), page.getByRole('link', {name: 'Download report ZIP'}).click()]))[0];
    const output = join(trial, 'sample-report.zip');
    await download.saveAs(output);
    const member = (zip, name) => execFileSync(python,
      ['-c', 'import sys,zipfile; sys.stdout.buffer.write(zipfile.ZipFile(sys.argv[1]).read(sys.argv[2]))', zip, name], {maxBuffer: 32 * 1024 * 1024});
    const cli = join(trial, 'cli.zip');
    execFileSync(python, ['cost_analyzer.py', example('synthetic70.rdw'), example('evidence89.rdw'), '--model', example('mvm-model.json'), '--map',
      example('synthetic70-map.csv'), '--contract', join(project, 'samples/demo-contract.json'), '--budget', join(project, 'samples/demo-budget.csv'),
      '--contract-product-costs', example('demo-contract-product-costs.csv'),
      '--show-prices', '--out', cli], {cwd: project});
    assert.deepEqual(JSON.parse(member(output, 'capacity.json')), JSON.parse(member(cli, 'capacity.json')));
    assert.deepEqual(JSON.parse(member(output, 'contract.json')), JSON.parse(member(cli, 'contract.json')));
    assert.deepEqual(JSON.parse(member(output, 'contract-product-costs.json')), JSON.parse(member(cli, 'contract-product-costs.json')));

    const summary = zip => JSON.parse(member(zip, 'summary.html').toString().match(/<script id="report" type="application\/json">([^<]*)/)[1]);
    const exportCopy = async (name, source) => {
      await page.getByRole('button', {name: 'Reports & export'}).click();
      const button = page.getByRole('button', {name: 'Download usage-only JSON'});
      assert.match(await page.locator('#usage-warning').innerText(), /all months.*CPC.*LPAR.*product.*pricing.*contracts.*No anonymization or access control/);
      const box = await button.boundingBox();
      assert.ok(box.x >= 0 && box.x + box.width <= page.viewportSize().width);
      const [file] = await Promise.all([page.waitForEvent('download'), button.click()]);
      assert.equal(file.suggestedFilename(), 'workbench-usage.json');
      await file.saveAs(join(trial, name));
      const raw = readFileSync(join(trial, name), 'utf8');
      assert.doesNotMatch(raw, /11\.37|1762\.35|966\.45|DEMO-DB|DEMO-OS|Renewal|secret|\.csv|\.json|\.rdw|\.zip|<script|contract|charge|price|currency|tariff|billing/i);
      const copy = JSON.parse(raw);
      assert.equal(raw, JSON.stringify(copy));
      assert.deepEqual(copy, expectedUsage(summary(source)));
      return copy;
    };
    const aliasButton = page.getByRole('button', {name: 'Download product JSON with aliases'});
    const exportAliases = async name => {
      await page.getByRole('button', {name: 'Reports & export'}).click();
      assert.match(await page.locator('#alias-warning').innerText(), /dates and times.*LPAR readings.*structure and activity may still identify the site/);
      const [file] = await Promise.all([page.waitForEvent('download'), aliasButton.press('Enter')]);
      assert.equal(file.suggestedFilename(), 'workbench-product-aliases.json');
      await file.saveAs(join(trial, name));
      const raw = readFileSync(join(trial, name), 'utf8');
      assert.doesNotMatch(raw, /CPC-[AB]|DEMO|DM0|Renewal|secret|11\.37|1762\.35|966\.45|\.csv|\.json|\.rdw|\.zip|contract|charge|price|currency|rate|tariff|billing/i);
      // A second, ordinary export must retain its names and otherwise be identical.
      const [plain] = await Promise.all([page.waitForEvent('download'), page.locator('#product-download').click()]);
      const original = readFileSync(await plain.path(), 'utf8');
      assert.match(original, /DEMO-REGISTERED/);
      assert.equal(raw, original.replaceAll('CPC-A', 'Machine-1').replaceAll('DEMO-REGISTERED', 'Product-1')
        .replaceAll('DEMOA1', 'Partition-1').replaceAll('DEMOA2', 'Partition-2'));
      return JSON.parse(raw);
    };
    await page.getByRole('button', {name: 'Overview'}).click();
    await page.locator('#cpc').selectOption('CPC-A');
    await page.locator('#scope').selectOption({label: 'DEMO-REGISTERED'});
    await exportAliases('demo-aliases.json');
    const originalUrl = await page.locator('#zip-download').getAttribute('href');
    const demoCopy = await exportCopy('demo.json', cli);
    assert.equal(await page.locator('#zip-download').getAttribute('href'), originalUrl);
    const [again] = await Promise.all([page.waitForEvent('download'), page.locator('#zip-download').click()]);
    await again.saveAs(join(trial, 'again.zip'));
    assert.deepEqual(readFileSync(join(trial, 'again.zip')), readFileSync(output));
    assert.match(await page.locator('#itemized-cost-table').textContent(), /60 DEMO/);

    // Reopen a CLI report while a priced report and a preview are still loaded.
    const chooseReport = async file => {
      const [chooser] = await Promise.all([page.waitForEvent('filechooser'), page.getByRole('button', {name: 'Open saved report'}).click()]);
      await chooser.setFiles(file);
    };
    await page.getByRole('button', {name: 'Overview'}).click();
    const before = requests.length;
    await chooseReport(cli);
    await wait(page, '#source-name', 'cli.zip');
    await checkChange();
    await checkSecond();
    assert.equal(await page.locator('#hour').inputValue(), '2025-01-10T10:00:00');
    await productRow('DEMO-REGISTERED').getByRole('button').click();
    assert.match(await page.locator('#contributors').innerText(), /155 = 100 \+ 55 MSU/);
    assert.match(await page.locator('#stats').innerText(), /4 \/ 744/);
    await page.locator('#cpc').selectOption('CPC-B');
    assert.match(await productRow('DEMO-DECLARED').innerText(), /Known inactive/);
    await page.getByRole('button', {name: 'Cost inputs', exact: true}).click();
    assert.doesNotMatch(await page.locator('[data-panel="costs"]').innerText(), /DEMO-DB|75 DEMO|50 DEMO/);
    await page.getByRole('button', {name: 'Reports & export'}).click();
    assert.equal(await page.locator('#report-card').isVisible(), false);
    assert.equal(await page.locator('#zip-download').isVisible(), false);
    await page.getByRole('button', {name: 'Overview'}).click();

    const reopen = async name => {
      await page.getByRole('button', {name: 'Overview'}).click();
      await chooseReport(join(trial, name));
      await wait(page, '#source-name', name);
    };
    await page.setViewportSize({width: 390, height: 844});
    assert.deepEqual(await exportCopy('shared.json', cli), demoCopy);
    await reopen('demo-aliases.json');
    assert.equal(await page.locator('#cpc').inputValue(), 'Machine-1');
    await productRow('Product-1').getByRole('button').click();
    assert.equal(await page.locator('#hour').inputValue(), '2025-01-10T10:00:00');
    assert.match(await page.locator('#contributors').innerText(), /155 = 100 \+ 55 MSU/);
    assert.match(await page.locator('#stats').innerText(), /4 \/ 744.*Hidden/s);
    await reopen('shared.json');
    await checkChange();
    await checkSecond();
    await productRow('DEMO-REGISTERED').getByRole('button').click();
    assert.match(await page.locator('#contributors').innerText(), /155 = 100 \+ 55 MSU/);
    assert.match(await page.locator('#stats').innerText(), /4 \/ 744.*Hidden/s);

    // Withholding the only active partition excludes the product, but does
    // not make the other partition a withheld member.
    const excludedModel = JSON.parse(readFileSync(example('evidence-model.json')));
    excludedModel.products['Whole CPC'] = excludedModel.products['DEMO-DECLARED'];
    excludedModel.exclude89 = [{cpc: 'CPC-A', lpars: ['DEMOA1'], products: ['DEMO-DECLARED'],
      start: '2025-01-10T10:00:00', resume: '2025-01-10T11:00:00'}];
    const modelFile = join(trial, 'exclude-declared.json'), excludedZip = join(trial, 'exclude-declared.zip');
    writeFileSync(modelFile, JSON.stringify(excludedModel));
    execFileSync(python, ['cost_analyzer.py', example('synthetic70.rdw'), example('evidence89.rdw'), '--model', modelFile,
      '--map', example('synthetic70-map.csv'), '--out', excludedZip], {cwd: project});
    for (const name of ['exclude-declared.zip', 'excluded-copy.json']) {
      if (name.endsWith('.json')) await exportCopy(name, excludedZip);
      await reopen(name);
      assert.equal(await page.locator('#hour').inputValue(), '2025-01-10T10:00:00');
      assert.match(await productRow('DEMO-DECLARED').innerText(), /Excluded by model/);
      for (const [lpar, status] of [['DEMOA1', 'Excluded by model'], ['DEMOA2', 'Outside this product scope']]) {
        await inspect(lpar);
        assert.deepEqual(await membership('DEMO-DECLARED').locator('td').allTextContents(), ['DEMO-DECLARED', '—', status]);
      }
      // An actual product can share the aggregate scope's name.
      await openPoints();
      await savePoint();
      await productRow('Whole CPC').getByRole('button').click();
      await savePoint();
      for (const [scope, msu] of [['Whole CPC', 155], ['Product Whole CPC', 100]]) {
        const label = `January 2025 · CPC-A · ${scope} · All LPARs · 2025-01-10 10:00`;
        assert.ok(await saved.getByText(label, {exact: true}).isVisible());
        assert.ok(await saved.getByRole('button', {name: 'Delete ' + label, exact: true}).isVisible());
        await saved.getByRole('button', {name: 'Restore ' + label, exact: true}).press('Enter');
        const expectedScope = `CPC-A · ${scope} · All LPARs`;
        assert.ok((await change.textContent()).startsWith(expectedScope));
        assert.ok((await page.locator('#threshold-scope').textContent()).endsWith(expectedScope));
        assert.ok((await page.locator('#contributor-time').innerText()).endsWith(` · ${msu} MSU`));
      }
    }

    // One reading differs below display precision. Only the reported
    // maximum belongs in the CPC picker, even when all labels round to 1.
    const times = Array.from({length: 744}, (_, h) => new Date(Date.UTC(2025, 0, 1, h)).toISOString().slice(0, 19));
    const row = {cpc: 'Synthetic', observed: 744, outside_model: 0};
    const flat = {
      format: demoCopy.format, missing: [],
      hours: times.map((hour, i) => ({cpc: row.cpc, hour, complete: true, lpar_means: {LP: i === 13 ? '1.000001' : '1'},
        product_means: {Inactive: '0'}, active_product_lpars: {Inactive: []}})),
      monthly: [{...demoCopy.monthly[0], rows: [
        {...row, product: null, levels: [['1.000001', [times[13]]]]},
        {...row, product: 'Inactive', levels: [['0', times]]},
        {...row, product: 'Unknown', observed: 0, levels: []}
      ]}]
    };
    const hostile = JSON.parse(JSON.stringify(flat).replaceAll('Synthetic', '=A1;@X|+Y').replaceAll('Inactive', ' -1,=2'));
    writeFileSync(join(trial, 'unsafe-names.json'), JSON.stringify(hostile));
    await reopen('unsafe-names.json');
    await page.locator('#scope').selectOption({label: '-1,=2'});
    const escaped = await hourlyCsv();
    assert.deepEqual(escaped[0].slice(2), [String.raw`\u003dA1\u003b\u0040X\u007c\u002bY`,
      String.raw`\u0020-1\u002c\u003d2`, '', times[0], '0', 'Known inactive']);
    writeFileSync(join(trial, 'flat.json'), JSON.stringify(flat));
    await reopen('flat.json');
    assert.match(await change.textContent(), /Change \+0\.000001 MSU/);
    assert.match(await dayChange.textContent(), /No comparison/);
    assert.deepEqual(await search('1.000000000000000001'), [['2025-01-01 13:00', '2025-01-01 13:00', '1']]);
    assert.deepEqual(await search('1.000001'), [['2025-01-01 13:00', '2025-01-01 13:00', '1']]);
    assert.deepEqual(await search('1.000001000000000001'), []);
    assert.ok((await dayCounts()).every(row => row[1] === '0'));
    assert.deepEqual(await search('0'), [['2025-01-01 00:00', '2025-01-31 23:00', '744']]);
    assert.deepEqual(await peakTimes(), [times[13]]);
    await page.locator('#scope').selectOption({label: 'Inactive'});
    assert.deepEqual(await peakTimes(), times);
    assert.deepEqual(await search('0'), [['2025-01-01 00:00', '2025-01-31 23:00', '744']]);
    assert.match(await page.locator('#peak-count').innerText(), /744/);
    await page.setViewportSize({width: 360, height: 844});
    for (const view of ['analyze', 'costs', 'reports', 'overview']) {
      await page.locator(`[data-view="${view}"]`).click();
      for (const [role, name] of [['button', 'Sign out'], ['link', 'Studio']]) {
        const box = await page.getByRole(role, {name, exact: true}).boundingBox();
        assert.ok(box && box.x >= 0 && box.x + box.width <= 360, `${name} must fit on ${view}`);
      }
    }
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    const peakBox = await picker.boundingBox();
    assert.ok(peakBox.x >= 0 && peakBox.x + peakBox.width <= 360);
    await page.setViewportSize({width: 390, height: 844});
    await page.locator('#jump-contributors').click();
    await page.keyboard.press('Tab');
    assert.ok(await picker.evaluate(el => el === document.activeElement));
    await picker.press('End');
    assert.equal(await page.locator('#hour').inputValue(), times.at(-1));
    await picker.selectOption(times[301]);
    assert.equal(await selectedDot(), times[301]);
    assert.match(await page.locator('#contributors').innerText(), /Known inactive.*0 MSU/s);
    await page.locator('#scope').selectOption({label: 'Unknown'});
    assert.ok(await picker.isHidden());
    assert.deepEqual(await peakTimes(), []);
    assert.match(await page.locator('#contributors').innerText(), /Unresolved product activity/);
    assert.equal(await runs.count(), 0);
    assert.match(await dayChange.textContent(), /No comparison.*Unresolved product activity/);
    // Separate a missing local label from an incomplete measurement.
    const gap = structuredClone(flat);
    gap.hours[5].complete = false;
    gap.hours[5].lpar_means = {};
    gap.hours.splice(2, 1);
    gap.monthly[0].rows = [{...gap.monthly[0].rows[0], outside_model: 1, observed: 742}];
    for (const hour of gap.hours) hour.product_means = hour.active_product_lpars = {};
    writeFileSync(join(trial, 'threshold-gaps.json'), JSON.stringify(gap));
    await reopen('threshold-gaps.json');
    for (const index of [3, 5, 6]) {
      await page.locator('#hour').selectOption(times[index]);
      assert.match(await change.textContent(), /No comparison/);
    }
    for (const index of [26, 29]) {
      await page.locator('#hour').selectOption(times[index]);
      assert.match(await dayChange.textContent(), /No comparison.*Previous day/);
      assert.equal(await page.locator('#day-change-table td').count(), 0);
    }
    assert.deepEqual(await secondTimes(), times.filter((_, i) => ![2, 5, 13].includes(i)));
    assert.equal(await minimum.inputValue(), '');
    assert.deepEqual(await search('1'), [
      ['2025-01-01 00:00', '2025-01-01 01:00', '2'],
      ['2025-01-01 03:00', '2025-01-01 04:00', '2'],
      ['2025-01-01 06:00', '2025-01-31 23:00', '738']
    ]);
    assert.deepEqual((await dayCounts()).at(-1), ['2025-01-01', '22', '22 / 24']);
    assert.deepEqual((await dayCounts())[0], ['2025-01-02', '24', '24 / 24']);
    assert.match(await page.locator('#threshold-days h3').last().innerText(), /Partial days/);
    await runs.last().locator('select').selectOption(times[301]);
    assert.equal(await selectedDot(), times[301]);
    assert.equal(await page.locator('#hour').inputValue(), times[301]);
    assert.deepEqual(await search(''), []);

    // The other LPAR defeats a one-partition reduction below the peak,
    // by less than a Number can represent at this magnitude.
    const shifted = structuredClone(flat);
    for (const [i, hour] of shifted.hours.entries()) {
      hour.lpar_means.B = i === 301 ? '1.000000000000000001' : '0';
      if (i === 301) hour.lpar_means.LP = '0';
      hour.product_means.Variable = i === 301 ? hour.lpar_means.B : hour.lpar_means.LP;
      hour.active_product_lpars.Variable = i === 301 ? ['B'] : ['LP'];
    }
    shifted.hours[301].active_product_lpars.Variable = ['LP', 'B'];
    shifted.hours[301].product_exclusions = {Variable: {status: 'partial', eligible_lpars: ['B'],
      withheld_active_lpars: ['LP'], raw_product_msu: '1.000000000000000001'}};

    shifted.monthly[0].rows.push({...row, product: 'Variable', levels: [['1.000001', [times[13]]]]});
    writeFileSync(join(trial, 'off-peak.json'), JSON.stringify(shifted));
    await reopen('off-peak.json');
    const openDays = () => page.locator('#daily-panel summary').click();
    const dailyRows = page.locator('#daily-table tbody tr');
    const dailyHours = day => day.locator('option:enabled').evaluateAll(opts => opts.map(opt => opt.value));
    await openDays();
    const precise = dailyRows.filter({hasText: '2025-01-13'});
    assert.equal(await precise.locator('td').nth(2).innerText(), '1.000000000000000001');
    assert.deepEqual(await dailyHours(precise), [times[301]]);
    await precise.locator('select').press('Home');
    assert.equal(await picker.inputValue(), '');
    assert.equal(await selectedDot(), times[301]);
    assert.match(await dayChange.textContent(), /Change \+0\.000000000000000001 MSU/);
    await page.locator('#lpar').selectOption('B');
    const partitionCsv = await hourlyCsv();
    assert.deepEqual(partitionCsv[301].slice(3), ['', 'B', times[301], '1.000000000000000001', 'Observed']);
    assert.deepEqual(partitionCsv[300].slice(6), ['0', 'Observed']);
    assert.match(await dayChange.textContent(), /0 MSU → .*1\.000000000000000001 MSU/);
    await page.locator('#lpar').selectOption('');
    await picker.selectOption(times[13]);
    assert.deepEqual(await secondTimes(), [times[301]]);
    assert.match(await page.locator('#second-count').innerText(), /1\.000000000000000001 MSU/);
    await page.locator('#single-panel summary').click();
    await page.locator('#single-target').fill('1');
    assert.deepEqual(await page.locator('#single-results tbody td').allTextContents(), [
      'B', 'Ruled out', '2025-01-01 13:00', '1.000001',
      'LP', 'Ruled out', '2025-01-13 13:00', '1.000000000000000001'
    ]);
    await page.locator('#scope').selectOption({label:'Inactive'});
    assert.match(await page.locator('#single-status').innerText(), /Target already met/);
    await page.locator('#scope').selectOption({label:'Unknown'});
    assert.match(await page.locator('#single-status').innerText(), /0 of 744 hours.*Incomplete evidence/);
    assert.equal(await page.locator('#single-results tbody tr').count(), 0);

    await page.locator('#scope').selectOption({label:'Variable'});
    assert.deepEqual(await secondTimes(), [times[301]]);
    await page.locator('#sensitivity-panel summary').click();
    const scenario = page.locator('#sensitivity-status');
    await page.locator('#sensitivity-target').fill('1');
    await page.locator('#sensitivity-limits input[name=LP]').fill('1');
    assert.match(await scenario.innerText(), /Adjusted peak 1.000000000000000001 MSU.*1 hour.*above target/);
    assert.deepEqual(await page.locator('#sensitivity-results tbody tr').first().locator('td').allTextContents(),
      ['2025-01-13 13:00', '1.000000000000000001', '1.000000000000000001', '0']);
    await page.locator('#sensitivity-limits input[name=B]').fill('0.9');
    assert.match(await scenario.innerText(), /Adjusted peak 1 MSU across 743 hour.*Target met/);

    await page.locator('#hour').selectOption(times[301]);
    assert.deepEqual(await page.locator('#day-change-table td').allTextContents(), [
      'B', 'Outside scope', '1.000000000000000001', '+1.000000000000000001',
      'LP', '1', 'Withheld', '-1'
    ]);

    // Optional real CLI output from examples/benchmark_month_capture.py.
    if (process.env.COST_ANALYZER_MONTH_ZIP) {
      const archive = join(trial, 'month.zip');
      copyFileSync(process.env.COST_ANALYZER_MONTH_ZIP, archive);
      for (const name of ['month.zip', 'month.json']) {
        await reopen(name);
        assert.match(await page.locator('#stats').innerText(), /25,857 MSU.*744 \/ 744/s);
        assert.deepEqual(await peakTimes(), [times[743]]);
        await productRow('BENCH REGISTERED').getByRole('button').click();
        assert.deepEqual(await peakTimes(), times.slice(742));
        await picker.selectOption(times[742]);
        const series = await hourlyCsv();
        assert.deepEqual(series.map(row => row[5]), times);
        assert.ok(series.every(row => row.slice(2, 5).join(',') === 'BENCH,BENCH REGISTERED,' && row[7] === 'Observed'));
        assert.deepEqual(series.filter(row => row[6] === '12920').map(row => row[5]), times.slice(742));
        const dayToggle = page.locator('#day-change-panel summary');
        await dayToggle.press('Enter');
        assert.match(await dayChange.innerText(), /BENCH REGISTERED.*2025-01-30 22:00 · 12512 MSU → 2025-01-31 22:00 · 12920 MSU · Change \+408 MSU/);
        assert.equal(await selectedDot(), times[742]);
        assert.deepEqual(await page.locator('#day-change-table tr td:last-child').allTextContents(), Array(17).fill('+24'));
        assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
        await dayToggle.press('Enter');
        assert.deepEqual(await search('12886'), [['2025-01-31 20:00', '2025-01-31 23:00', '4']]);
        assert.deepEqual(await dayCounts(), [['2025-01-31', '4', '24 / 24'],
          ...Array.from({length: 30}, (_, i) => [times[i * 24].slice(0, 10), '0', '24 / 24'])]);
        const dayMatches = page.getByLabel('Matching hours on 2025-01-31');
        assert.deepEqual(await dayMatches.locator('option:enabled').evaluateAll(opts => opts.map(o => o.value)), times.slice(740));
        await dayMatches.press('Home');
        assert.equal(await selectedDot(), times[740]);
        assert.ok(await page.locator('#contributors-title:focus').count());
        assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
        await runs.locator('select').selectOption(times[741]);
        assert.equal(await selectedDot(), times[741]);
        assert.equal(await picker.inputValue(), '');
        assert.match(await page.locator('#contributor-time').innerText(), /12,886 MSU/);
        assert.deepEqual(await search('12920'), [['2025-01-31 22:00', '2025-01-31 23:00', '2']]);
        const box = await picker.boundingBox();
        assert.ok(box.x >= 0 && box.x + box.width <= 390);
        for (const h of [742, 743]) {
          await picker.selectOption(times[h]);
          assert.equal(await selectedDot(), times[h]);
          assert.equal(await page.locator('#hour').inputValue(), times[h]);
          assert.match(await page.locator('#contributor-time').innerText(), /BENCH REGISTERED · 12,920 MSU/);
          assert.match(await page.locator('#contributors .breakdown-total').innerText(), /^12,920 =/);
          const bars = await page.locator('#contributors .bar-item').evaluateAll(items =>
            items.map(item => [item.querySelector('span').textContent, item.querySelector('strong').textContent]));
          assert.deepEqual(bars, Array.from({length: 17}, (_, i) => {
            const writer = 2 * i + 2 - h % 2;
            return ['LP' + String(writer).padStart(2, '0'), (writer + h) + ' MSU'];
          }));
        }
        if (name === 'month.zip') await exportCopy('month.json', archive);
      }
    }
    await page.setViewportSize({width: 1440, height: 960});

    // The same measured hours must export identically with either CLI price setting.
    const model = JSON.parse(readFileSync(example('reductions-model.json')));
    model.products['DEMO-REGISTERED'].bands[0].rate = '11.37';
    const tariff = join(trial, 'secret-model.json');
    writeFileSync(tariff, JSON.stringify(model));
    let unpriced;
    for (const show of [false, true]) {
      const name = show ? 'priced.zip' : 'hidden.zip', zip = join(trial, name);
      execFileSync(python, ['cost_analyzer.py', example('synthetic70.rdw'), example('evidence89.rdw'), '--model', tariff,
        '--map', example('synthetic70-map.csv'), ...(show ? ['--show-prices'] : []), '--out', zip], {cwd: project});
      const peaks = summary(zip).peaks.filter(row => row.product === 'DEMO-REGISTERED');
      assert.deepEqual(peaks.map(row => row.peak_msu), ['155', '85']);
      assert.deepEqual(peaks.map(row => row.charge), show ? ['1762.35', '966.45'] : [undefined, undefined]);
      await reopen(name);
      const copy = await exportCopy('tariff-free.json', zip);
      if (show) assert.deepEqual(copy, unpriced);
      else unpriced = copy;
    }

    // The original priced ZIP carries scoped rates. The usage copy keeps only measured evidence.
    const tierReport = (name, ...flags) => {
      execFileSync(python, ['examples/make_base_tier_pricing_demo.py', trial, ...flags], {cwd: project});
      const zip = join(trial, name);
      execFileSync(python, ['cost_analyzer.py', join(trial, 'base-tier-monthly.rdw'), '--model', join(trial, 'base-tier-monthly-model.json'),
        '--activity', join(trial, 'base-tier-activity.csv'), '--map', example('synthetic70-map.csv'),
        '--contract', example('demo-product-usage-contract.json'), '--budget', example('demo-product-usage-budget.csv'),
        '--contract-product-history', example('demo-product-usage-history.csv'), '--show-prices', '--out', zip], {cwd: project});
      return zip;
    };
    const pricedTiers = tierReport('priced-tiers.zip');
    const selectedTier = data => data.monthly[1].rows.find(r => r.cpc === 'CPC-A' && r.product === 'AT-TIER');
    assert.equal(selectedTier(summary(pricedTiers)).target_available, true);
    assert.equal(selectedTier(summary(pricedTiers)).tier_details[1].rate, '4.25');
    assert.equal(summary(pricedTiers).monthly_comparison.prices['2024-02']['CPC-A']['AT-TIER']['Site scenario'].charge, '123');
    await reopen('priced-tiers.zip');
    const usageCopy = await exportCopy('tiers.json', pricedTiers);
    assert.ok(!('monthly_comparison' in usageCopy));
    const measured = selectedTier(usageCopy);
    assert.equal(measured.levels[0][0], '11');
    assert.ok(!('tier_details' in measured));
    assert.ok(!('target_available' in measured));

    const exclusionRows = page.locator('#exclusion-table tbody tr');
    const openExclusions = async counts => {
      await page.locator('#exclusion-panel summary').click();
      await wait(page, '#exclusion-summary', counts);
    };
    let assumptions;
    const loadLimits = async (plan, valid) => {
      const [chooser] = await Promise.all([page.waitForEvent('filechooser'), page.locator('#assumptions-open').click()]);
      await chooser.setFiles({name: 'limits.json', mimeType: 'application/json', buffer: Buffer.from(JSON.stringify(plan))});
      await wait(page, '#assumptions-status', valid ? 'recalculated' : 'Cannot apply');
      assert.equal(await page.locator('#sensitivity-results table').count(), valid ? 1 : 0);
      assert.equal(await page.locator('#assumptions-save').isDisabled(), !valid);
    };
    const productButton = page.getByRole('button', {name: 'Download selected product JSON'});
    assert.ok(await productButton.isDisabled());
    assert.ok(await aliasButton.isDisabled());
    for (const incomplete of [false, true]) {
      const name = incomplete ? 'partial.json' : 'february.json';
      if (incomplete) {
        tierReport('partial.zip', '--gap');
        await reopen('partial.zip');
        await page.locator('#scope').selectOption({label: 'EXCLUDED'});
        await page.getByRole('button', {name: 'Reports & export'}).click();
        const [january] = await Promise.all([page.waitForEvent('download'), productButton.click()]);
        const januaryCopy = JSON.parse(readFileSync(await january.path(), 'utf8'));
        assert.deepEqual(januaryCopy.missing, [], 'February gaps stay out of January');
        assert.equal(januaryCopy.hours.length, 744);
        assert.equal(januaryCopy.hours.at(-1).product_exclusions.EXCLUDED.status, 'excluded');
        await page.getByRole('button', {name: 'Overview'}).click();
      } else await page.getByRole('button', {name: 'Overview'}).click();
      await page.locator('#month').selectOption('2024-02');
      await page.locator('#cpc').selectOption('CPC-A');
      await page.locator('#scope').selectOption({label: 'EXCLUDED'});
      const count = incomplete ? 695 : 696;
      await openExclusions('Affected hours: ' + count + ' (' + count + ' full, 0 partial)');
      if (incomplete) assert.match(await page.locator('#exclusion-summary').innerText(), /1 missing capacity/);
      assert.deepEqual(await exclusionRows.first().locator('td').allTextContents(),
        ['2024-03-01 23:00', 'Full', 'DEMOA1 (11 MSU)', '11', '—']);
      assert.deepEqual(await exclusionRows.nth(1).locator('td').allTextContents(),
        ['2024-03-01 22:00', 'Full', 'DEMOA1 (0 MSU)', '0', '—']);
      await exclusionRows.first().getByRole('button').press('Enter');
      assert.equal(await page.locator('#hour').inputValue(), '2024-03-01T23:00:00');
      assert.equal(await page.evaluate(() => document.activeElement.id), 'contributors-title');
      assert.match(await page.locator('#contributor-note').innerText(), /DEMOA1 .*11 MSU/);
      await page.locator('#lpar').selectOption('DEMOA2');
      assert.equal(await exclusionRows.count(), 0);
      await page.locator('#lpar').selectOption('');
      await page.locator('#scope').selectOption({label: 'INACTIVE'});
      assert.equal(await exclusionRows.count(), 0);
      await page.locator('#exclusion-panel summary').click();
      await page.locator('#scope').selectOption({label: 'AT-TIER'});
      if (!incomplete) {
        await page.locator('#sensitivity-panel summary').click();
        await page.locator('#sensitivity-limits [name="DEMOA1"]').fill('10');
        const [limits] = await Promise.all([page.waitForEvent('download'), page.locator('#assumptions-save').click()]);
        assert.equal(limits.suggestedFilename(), 'workbench-limits.json');
        assumptions = JSON.parse(readFileSync(await limits.path(), 'utf8'));
        await page.locator('#month').selectOption('2024-01');
        await page.locator('#scope').selectOption({label: 'AT-TIER'});
        await loadLimits(assumptions, false);
        await page.locator('#month').selectOption('2024-02');
        await page.locator('#scope').selectOption({label: 'AT-TIER'});
      }
      await page.locator('#lpar').selectOption('DEMOA1');
      await page.getByRole('button', {name: 'Reports & export'}).click();
      assert.match(await page.locator('#usage-selection').innerText(), /2024-02.*CPC-A.*AT-TIER/);
      assert.match(await page.locator('#product-warning').innerText(), /Whole CPC usage and all LPAR identifiers and readings remain visible/);
      const [file] = await Promise.all([page.waitForEvent('download'), productButton.click()]);
      assert.equal(file.suggestedFilename(), 'workbench-product-usage.json');
      await file.saveAs(join(trial, name));
      const raw = readFileSync(join(trial, name), 'utf8');
      assert.doesNotMatch(raw, /2024-01|2024-02-01|CPC-B|DEMOB1|ABOVE|ZERO|INACTIVE|LEGACY|NAMED-TABLE|139\.25|4\.25|2\.50|Site|MLC|renewal|scenario|contract|charge|price|rate|currency|tariff|billing|\.csv|\.json|\.rdw|\.zip/i);
      const copy = JSON.parse(raw);
      assert.equal(raw, JSON.stringify(copy));
      assert.doesNotMatch(raw, /EXCLUDED/);
      assert.equal(copy.hours.length, 696);
      assert.equal(copy.hours[0].hour, '2024-02-02T00:00:00');
      assert.equal(copy.hours[0].complete, !incomplete);
      assert.deepEqual(copy.missing, incomplete ? [{cpc: 'CPC-A', lpar: 'DEMOA1'}] : []);
      assert.equal(copy.hours.at(-1).hour, '2024-03-01T23:00:00');
      assert.deepEqual(copy.hours.at(-1).lpar_means, {DEMOA1: '11', DEMOA2: '10'});
      if (!incomplete) {
        assert.deepEqual(assumptions, {format: 'workbench-limits-v1', usage: '2024-02', cpc: 'CPC-A',
          product: 'AT-TIER', sha256: require('node:crypto').createHash('sha256').update(raw).digest('hex'),
          limits: [['DEMOA1', '10']], target: '', interval: null});
        const feb = usageCopy.monthly[1];
        const hours = usageCopy.hours.filter(h => h.cpc === 'CPC-A' && h.hour >= feb.period_start).map(h => ({...h,
          product_means: {'AT-TIER': h.product_means['AT-TIER']}, active_product_lpars: {'AT-TIER': ['DEMOA1']}, product_exclusions: {}}));
        const rows = feb.rows.filter(r => r.cpc === 'CPC-A' && [null, 'AT-TIER'].includes(r.product));
        assert.deepEqual(copy, {format: usageCopy.format, hours, monthly: [{...feb, rows}], missing: []});
        await exportCopy('still-full.json', pricedTiers);
      }
      await reopen(name);
      const coverage = incomplete ? '695 / 696' : '696 / 696';
      assert.match(await page.locator('#stats').innerText(), /21 MSU/);
      assert.ok((await page.locator('#stats').innerText()).includes(coverage));
      await page.locator('#scope').selectOption({label: 'AT-TIER'});
      assert.match(await page.locator('#stats').innerText(), /11 MSU/);
      assert.ok((await page.locator('#stats').innerText()).includes(coverage));
      assert.equal(await page.locator('#hour').inputValue(), '2024-03-01T23:00:00');
      await page.locator('#sensitivity-panel summary').click();
      await loadLimits(assumptions, !incomplete);
      if (!incomplete) {
        assert.match(await scenario.innerText(), /Checked 696 of 696 hours.*Observed peak 11 MSU.*Adjusted peak 10 MSU/);
        for (const override of [{peak: 1}, {sha256: '0'.repeat(64)}, {limits: [['DEMOA1', '-1']]},
          {interval: {first: '2024-01-01T00:00:00', last: copy.hours[0].hour}},
          {limits: [['OTHER', '1']]}, {limits: [['DEMOA1', '1'], ['DEMOA1', '2']]}]) {
          await loadLimits({...assumptions, ...override}, false);
        }
        const last = copy.hours.at(-1).hour;
        await loadLimits({...assumptions, limits: [['DEMOA1', '9.5']], interval: {first: last, last}, target: '10'}, true);
        assert.match(await scenario.innerText(), /inclusive.*Adjusted peak 9.5 MSU.*Target met/);

        // A changed off-peak reading keeps the scope, peak and coverage intact.
        copy.hours[0].lpar_means.DEMOA2 = '1';
        writeFileSync(join(trial, 'changed.json'), JSON.stringify(copy));
        await reopen('changed.json');
        await page.locator('#scope').selectOption({label: 'AT-TIER'});
        await page.locator('#sensitivity-panel summary').click();
        await loadLimits(assumptions, false);
      }
    }

    // A whole-CPC exclusion can apply even without any active member.
    const inactive = usageCopy.hours.find(point => point.cpc === 'CPC-A' && point.hour === '2024-03-01T22:00:00');
    inactive.active_product_lpars.EXCLUDED = [];
    inactive.product_exclusions.EXCLUDED.withheld_active_lpars = [];
    writeFileSync(join(trial, 'inactive.json'), JSON.stringify(usageCopy));
    await reopen('inactive.json');
    await page.locator('#month').selectOption('2024-02');
    await page.locator('#scope').selectOption({label: 'EXCLUDED'});
    await openExclusions('Affected hours: 695 (695 full, 0 partial)');
    assert.match(await page.locator('#exclusion-summary').innerText(), /1 full exclusions without active LPARs/);
    assert.equal(await exclusionRows.nth(1).locator('td').first().innerText(), '2024-03-01 21:00');

    execFileSync(python, ['examples/make_late_input_demo.py', trial], {cwd: project});
    const buildDays = (source, name) => execFileSync(python, ['cost_analyzer.py', join(trial, source), '--model', join(trial, 'contributors-model.json'),
      '--map', join(trial, 'contributors-map.csv'), '--activity', join(trial, 'contributors-activity.csv'), '--out', join(trial, name)], {cwd: project});
    buildDays('contributors-capture.rdw', 'contributors.zip');
    await reopen('contributors.zip');
    await page.locator('#scope').selectOption({label: 'DEMO-PRODUCT'});
    await picker.selectOption('2024-02-01T22:00:00');
    await inspect('SPARE');
    assert.deepEqual(await membership('DEMO-PRODUCT').locator('td').allTextContents(), ['DEMO-PRODUCT', '0', 'Included']);
    assert.deepEqual(await membership('DEMO-CHANGED-SCOPE').locator('td').allTextContents(), ['DEMO-CHANGED-SCOPE', '—', 'Outside this product scope']);

    await page.setViewportSize({width: 390, height: 844});
    const lastDay = dailyRows.last();
    const checkDay = async (coverage, peak) => {
      await openDays();
      await lastDay.waitFor();
      assert.equal(await dailyRows.count(), 31);
      assert.deepEqual((await lastDay.locator('td').allTextContents()).slice(0, 3), ['2024-02-01', coverage, peak]);
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    };
    for (const file of ['contributors.zip', 'contributors.json']) {
      if (file.endsWith('.json')) {
        await exportCopy(file, join(trial, 'contributors.zip'));
        await reopen(file);
        await page.locator('#scope').selectOption({label: 'DEMO-PRODUCT'});
      }
      await checkDay('24 / 24', '100');
      assert.deepEqual(await dailyHours(lastDay), ['2024-02-01T22:00:00', '2024-02-01T23:00:00']);
      await lastDay.locator('select').press('End');
      assert.equal(await selectedDot(), '2024-02-01T23:00:00');
      assert.ok(await page.locator('#contributors-title:focus').count());
      assert.equal(await page.locator('#month').inputValue(), '2024-01');
      await page.locator('#lpar').selectOption('ALPHA');
      assert.equal(await lastDay.locator('td').nth(2).innerText(), '70.5');
      await lastDay.locator('select').press('Home');
      assert.equal(await selectedDot(), '2024-02-01T22:00:00');
      assert.equal(await page.locator('#lpar').inputValue(), 'ALPHA');
      assert.equal(await saved.textContent(), '');
      const address = page.url();
      await openPoints();
      await savePoint();
      await savePoint();
      assert.match(await page.locator('#point-status').innerText(), /already saved/);
      await page.locator('#month').selectOption('2024-02');
      await page.locator('#lpar').selectOption('BETA');
      await page.locator('#hour').selectOption('2024-02-02T00:00:00');
      assert.match(await dayChange.textContent(), /2024-02-01 00:00.*No comparison.*Outside this usage window/);
      await savePoint();
      assert.equal(await saved.getByRole('button').count(), 4);
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      const restorePoint = async (name, month, hour, msu) => {
        await saved.getByRole('button', {name: new RegExp('^Restore .*Product DEMO-PRODUCT · LPAR ' + name)}).press('Enter');
        assert.ok(await page.locator('#contributors-title:focus').count());
        assert.equal(await page.locator('#month').inputValue(), month);
        assert.equal(await page.locator('#lpar').inputValue(), name);
        assert.equal(await selectedDot(), hour);
        assert.equal(await page.locator('#contributor-time').innerText(),
          hour.replace('T', ' ').slice(0, 16) + ' · site-local hour · CPC-A · DEMO-PRODUCT · ' + name + ' · ' + msu + ' MSU');
      };
      await restorePoint('ALPHA', '2024-01', '2024-02-01T22:00:00', '70.5');
      await restorePoint('BETA', '2024-02', '2024-02-02T00:00:00', '80');
      await saved.getByRole('button', {name: /^Delete .*LPAR BETA/}).press('Enter');
      assert.equal(await saved.getByRole('button').count(), 2);
      assert.doesNotMatch(await saved.innerText(), /BETA/);
      await restorePoint('ALPHA', '2024-01', '2024-02-01T22:00:00', '70.5');
      assert.equal(page.url(), address);
      assert.deepEqual(await page.evaluate(() => [localStorage.length, sessionStorage.length]), [0, 0]);
      await page.locator('#lpar').selectOption('SPARE');
      assert.equal(await lastDay.locator('td').nth(2).innerText(), '0');
      assert.equal((await dailyHours(lastDay)).length, 24);
    }
    buildDays('without-boundary-day.rdw', 'late.zip');
    await reopen('late.zip');
    assert.equal(await saved.textContent(), '');
    assert.equal(await page.locator('#point-status').textContent(), '');
    await page.locator('#scope').selectOption({label: 'DEMO-PRODUCT'});
    await checkDay('12 / 24', '11');
    assert.deepEqual(await dailyHours(lastDay), Array.from({length: 12}, (_, i) => '2024-02-01T' + String(i).padStart(2, '0') + ':00:00'));
    await page.setViewportSize({width: 1440, height: 960});

    execFileSync(python, ['examples/make_monthly_container_peaks_demo.py', trial], {cwd: project});
    const tie = join(trial, 'tie.zip');
    execFileSync(python, ['cost_analyzer.py', join(trial, 'monthly-container-demo.rdw'), '--model', join(trial, 'monthly-container-demo.json'),
      '--map', example('tenant-report-classes-map.csv'), '--out', tie], {cwd: project});
    await reopen('tie.zip');
    const tied = await exportCopy('ties.json', tie);
    const peak = tied.monthly[0].rows.find(row => row.product === 'DEMO <REGISTERED>');
    assert.deepEqual(peak.levels, [['69.75', ['2025-01-10T10:00:00', '2025-01-10T11:00:00']]]);
    await reopen('ties.json');
    await page.locator('#scope').selectOption({label: peak.product});
    assert.deepEqual(await peakTimes(), peak.levels[0][1]);
    await picker.selectOption('2025-01-10T10:00:00');
    assert.match(await page.locator('#contributor-note').innerText(), /DEMOA2.*70.75 MSU/);
    await page.locator('#hour').selectOption('2025-01-10T11:00:00');
    assert.match(await page.locator('#contributors').innerText(), /69.75 = 68.75 \+ 1 MSU/);
    assert.equal(await picker.inputValue(), '2025-01-10T11:00:00');

    // Unrecognized fields even inside an EXCLUDE89 decision cannot reappear on export.
    tied.prices = true;
    tied.monthly[0].billing = 'secret';
    peak.charge = 'secret';
    tied.hours[2].product_exclusions[peak.product].contract = 'secret';
    writeFileSync(join(trial, 'extras.json'), JSON.stringify(tied));
    await reopen('extras.json');
    assert.doesNotMatch(await page.locator('#stats').innerText(), /secret|Estimate/);
    await exportCopy('clean.json', tie);
    await page.getByRole('button', {name: 'Overview'}).click();
    writeFileSync(join(trial, 'version.json'), JSON.stringify({...tied, format: 'workbench-usage-v2'}));
    peak.levels[0][1].pop();
    writeFileSync(join(trial, 'missing-tie.json'), JSON.stringify(tied));
    const higher = structuredClone(tied);
    higher.hours[3].product_means[peak.product] = '69.750000001';
    writeFileSync(join(trial, 'higher.json'), JSON.stringify(higher));
    peak.levels[0][1].push('2025-01-10T11:00:00');
    peak.observed--;
    writeFileSync(join(trial, 'bad-coverage.json'), JSON.stringify(tied));

    // HTML outside the inert evidence block must never become a preview or trigger requests.
    execFileSync(python, ['-c', `
import sys, zipfile, pathlib, re, json
root = pathlib.Path(sys.argv[1])
html = zipfile.ZipFile(root / 'cli.zip').read('summary.html').decode()
def save(name, text):
    with zipfile.ZipFile(root / name, 'w') as z: z.writestr('summary.html', text)
save('inert.zip', '<img src="/unexpected"><script>fetch("/unexpected")</script>' + html)
match = re.search('<script id="report" type="application/json">([^<]*)', html)
data = json.loads(match[1])
data['hours'][-1]['product_means']['DEMO-REGISTERED'] = 'Infinity'
save('invalid.zip', html.replace(match[1], json.dumps(data)))
data = json.loads(match[1])
data['hours'][0]['product_exclusions'] = {'DEMO-REGISTERED': dict(status='excluded', eligible_lpars=['DEMOA1'],
    withheld_active_lpars=[], raw_product_msu='70')}
save('conflict.zip', html.replace(match[1], json.dumps(data)))
data = json.loads(match[1])
del data['hours'][0]['lpar_means']['DEMOA2']
save('incomplete.zip', html.replace(match[1], json.dumps(data)))
with (root / 'large.zip').open('wb') as f: f.truncate(128 * 1024 * 1024 + 1)
`, trial]);
    await chooseReport(join(trial, 'inert.zip'));
    await wait(page, '#source-name', 'inert.zip');
    for (const [file, message] of [
      ['missing-tie.json', 'usage-only JSON'], ['higher.json', 'usage-only JSON'],
      ['version.json', 'usage-only JSON'], ['bad-coverage.json', 'usage-only JSON'],
      ['invalid.zip', 'intact ZIP'], ['conflict.zip', 'intact ZIP'], ['incomplete.zip', 'intact ZIP'],
      ['large.zip', '128 MiB'], [example('synthetic70.rdw'), 'Analyze files']
    ]) {
      await chooseReport(resolve(trial, file));
      await wait(page, '#announcement', message);
      assert.equal(await page.locator('#month option').count(), 0);
      assert.equal(await picker.locator('option').count(), 0);
      assert.equal(await page.locator('#product-breakdown').textContent(), '');
      assert.equal(await page.locator('#capacity-chart').textContent(), '');
      assert.equal(await page.locator('#usage-source').textContent(), '');
      assert.equal(await page.locator('#usage-copy').evaluate(el => el.hidden), true);
      assert.equal(await page.locator('#zip-download').getAttribute('href'), null);
    }
    await chooseReport(cli);
    await wait(page, '#source-name', 'cli.zip');
    assert.ok(!requests.slice(before).some(([,address]) => /unexpected|browser-workbench-worker|runtime-assets/.test(address)));
    await page.getByRole('button', {name: 'Clear files and results'}).click();
    assert.equal(await page.locator('#usage-copy').evaluate(el => el.hidden), true);
    await reopen('shared.json');
    await openPoints();
    await savePoint();
    assert.ok(await saved.innerText());
    // Reset in the same event loop turn, before the export worker can answer.
    const staleDownloads = [];
    const recordDownload = file => staleDownloads.push(file.suggestedFilename());
    page.on('download', recordDownload);
    await page.evaluate(() => {
      document.querySelector('#usage-download').click();
      document.querySelector('#clear-saved').click();
    });
    assert.equal(await saved.textContent(), '');
    assert.equal(await page.locator('#saved-report').inputValue(), '');
    assert.equal(await picker.locator('option').count(), 0);
    assert.equal(await page.locator('#usage-copy').evaluate(el => el.hidden), true);
    assert.equal(await page.locator('#contributors').textContent(), '');

    await page.getByRole('button', {name: 'Analyze files', exact: true}).click();
    const utf8File = join(trial, 'résumé.rdw');
    copyFileSync(example('synthetic70.rdw'), utf8File);
    await page.locator('#smf-files').setInputFiles(utf8File);
    await page.getByRole('button', {name: 'Analyze in browser'}).click();
    await page.locator('#quick').waitFor({state: 'visible'});
    assert.equal(await page.locator('#source-name').textContent(), 'résumé.rdw');
    assert.match(await page.locator('#quick').innerText(), /SMF records\s+48/);
    assert.match(await page.locator('#registration-note').innerText(), /No SMF 89-1 records were found/);
    assert.equal(await page.locator('#zip-download').isVisible(), false);

    assert.equal(await page.locator('#usage-copy').evaluate(el => el.hidden), true);
    page.off('download', recordDownload);
    assert.deepEqual(staleDownloads, []);
    // This six-hour fixture crosses a site-local day-2 usage boundary and has both
    // a missing capacity interval and unresolved activity; it is not calendar grouping.
    execFileSync(python, ['examples/make_usage_period_demo.py', trial], {cwd: project});
    const chargeSource = join(trial, 'partial-charge.csv');
    const budget = readFileSync(join(project, 'samples/demo-budget.csv'), 'utf8');
    writeFileSync(chargeSource, budget.replace('2025-04,75,,80,', '2025-04,75,,,'));
    await page.getByRole('button', {name: 'Analyze files', exact: true}).click();
    await page.locator('#smf-files').setInputFiles([join(trial, 'usage-period70.rdw'), join(trial, 'usage-period89.rdw')]);
    await page.getByText('Framing and site inputs').click();
    await page.locator('input[name="model"]').setInputFiles(join(trial, 'usage-period-model.json'));
    await page.locator('input[name="mapping"]').setInputFiles(example('synthetic70-map.csv'));
    await page.getByText('Optional cost inputs and analysis settings').click();
    await page.locator('input[name="contract_config"]').setInputFiles(join(project, 'samples/demo-contract.json'));
    await page.locator('input[name="budget"]').setInputFiles(chargeSource);
    await page.getByLabel('Include cost amounts in the analysis').check();
    await page.getByRole('button', {name: 'Analyze in browser'}).click();
    await page.locator('#modeled').waitFor({state: 'visible', timeout: 65000});
    assert.deepEqual(await page.locator('#month option').evaluateAll(options => options.map(item => item.value)), ['2024-01', '2024-02']);
    await page.locator('#scope').selectOption({label: 'DEMO-REGISTERED'});
    assert.match(await page.locator('#stats').innerText(), /155 MSU/);
    assert.match(await page.locator('#chart-period').innerText(), /Day-2 usage period/);
    assert.deepEqual(await peakTimes(), ['2024-02-01T23:00:00']);
    const dayTwo = await hourlyCsv();
    assert.deepEqual(dayTwo[0].slice(0, 6), ['2024-01', 'bmc', 'CPC-A', 'DEMO-REGISTERED', '', '2024-01-02T00:00:00']);
    assert.equal(dayTwo.at(-1)[5], '2024-02-01T23:00:00');
    assert.deepEqual(dayTwo.at(-4).slice(6), ['50', 'Partially excluded by EXCLUDE89']);
    for (const reason of ['Missing capacity', 'Unresolved product activity'])
      assert.ok(dayTwo.some(row => !row[6] && row[7] === reason));
    await page.getByText('Hourly values and evidence status').click();
    assert.match(await page.locator('#hour-table').innerText(), /Missing capacity/);
    assert.match(await page.locator('#hour-table').innerText(), /Unresolved product activity/);
    assert.match(await page.locator('#hour-table').innerText(), /50\s+250\s+Partially excluded by EXCLUDE89/);
    await openExclusions('Affected hours: 1 (0 full, 1 partial)');
    assert.deepEqual(await exclusionRows.locator('td').allTextContents(),
      ['2024-02-01 20:00', 'Partial', 'DEMOA1 (200 MSU)', '250', '50']);
    await exclusionRows.getByRole('button').click();
    assert.equal(await page.locator('#hour').inputValue(), '2024-02-01T20:00:00');
    await page.locator('#exclusion-panel summary').click();
    const periodUrl = await page.locator('#zip-download').getAttribute('href');
    await page.getByRole('button', {name: 'Analyze files', exact: true}).click();
    await page.getByText('Check this workstation').click();
    let missingAsset;
    const checked = [];
    const localOnly = route => {
      const request = route.request(), address = new URL(request.url());
      checked.push([request.method(), address.origin, address.pathname]);
      if (address.origin !== url || request.method() !== 'GET') return route.abort();
      if (address.pathname === missingAsset) return route.fulfill({status: 404});
      return route.continue();
    };
    await page.context().route('**/*', localOnly);
    const checkEngine = async (missing, message) => {
      missingAsset = missing;
      await page.locator('#check-engine').press('Enter');
      await page.waitForFunction(() => !document.querySelector('#check-engine').disabled, null, {timeout: 130000});
      assert.match(await page.locator('#engine-status').innerText(), message);
      assert.equal(await page.locator('#zip-download').getAttribute('href'), periodUrl);
      assert.equal(await page.locator('#hour').inputValue(), '2024-02-01T20:00:00');
      assert.match(await page.locator('#file-list').innerText(), /usage-period70.rdw/);
    };
    await checkEngine('/demo/evidence89.rdw', /Loading demo files failed.*retry/);
    await checkEngine('/runtime-assets/workbench-python.zip', /Starting the packaged engine failed.*retry/);
    await checkEngine(null, /Passed.*CPC-A 155 = 100 \+ 55 MSU.*CPC-B 85 MSU/);
    assert.ok(checked.every(([method, origin]) => method === 'GET' && origin === url));
    assert.deepEqual([...new Set(checked.map(item => item[2]).filter(path => path.startsWith('/demo/')))].sort(),
      ['/demo/evidence89.rdw', '/demo/mvm-model.json', '/demo/synthetic70-map.csv', '/demo/synthetic70.rdw']);
    await page.context().unroute('**/*', localOnly);
    await page.getByRole('button', {name: 'Overview', exact: true}).click();
    assert.match(await page.locator('#contributor-note').innerText(), /DEMOA1.*250 MSU/);
    assert.deepEqual(await productRow('DEMO-REGISTERED').locator('td').allTextContents(), ['DEMO-REGISTERED', '50', '250', 'Partially excluded by EXCLUDE89']);
    await page.locator('#month').selectOption('2024-02');
    assert.equal(await page.locator('#scope option:checked').textContent(), 'DEMO-REGISTERED');
    assert.match(await page.locator('#stats').innerText(), /145 MSU/);
    await page.getByRole('button', {name: 'Cost inputs'}).click();
    await page.locator('#billing-month').selectOption('2025-04');
    assert.match(await page.locator('#contract-table').innerText(), /Unavailable/);
    assert.match(await page.locator('#cost-stats').innerText(), /Unavailable · not zero/);
    assert.match(await page.locator('#contract-note').innerText(), /partial-charge.csv/);
    const period = join(trial, 'period.zip');
    execFileSync(python, ['cost_analyzer.py', join(trial, 'usage-period70.rdw'), join(trial, 'usage-period89.rdw'),
      '--model', join(trial, 'usage-period-model.json'), '--map', example('synthetic70-map.csv'), '--out', period], {cwd: project});
    await exportCopy('period.json', period);
    assert.ok(await page.getByLabel('Include cost amounts in the analysis').isChecked());
    await reopen('period.json');
    assert.deepEqual(await page.locator('#month option').evaluateAll(options => options.map(item => item.value)), ['2024-01', '2024-02']);
    await page.locator('#scope').selectOption({label: 'DEMO-REGISTERED'});
    assert.match(await page.locator('#hour-table').innerText(), /Partially excluded by EXCLUDE89.*Missing capacity.*Unresolved product activity/s);
    await page.locator('#month').selectOption('2024-02');
    assert.match(await page.locator('#stats').innerText(), /145 MSU/);
    assert.match(await page.locator('#hour-table').innerText(), /Excluded by model/);
    assert.deepEqual(await peakTimes(), ['2024-02-02T00:00:00']);
    await exportAliases('withheld.json');
    await reopen('withheld.json');
    await page.locator('#scope').selectOption({label: 'Product-1'});
    assert.match(await page.locator('#hour-table').innerText(), /Excluded by model/);
    await reopen('period.json');
    await page.locator('#scope').selectOption({label: 'DEMO-REGISTERED'});
    const aliased = await exportAliases('gaps.json');
    assert.deepEqual(aliased.missing, [{cpc: 'Machine-1', lpar: 'Partition-2'}]);
    await reopen('gaps.json');
    await page.locator('#scope').selectOption({label: 'Product-1'});
    assert.match(await page.locator('#hour-table').innerText(), /Partially excluded by EXCLUDE89.*Missing capacity.*Unresolved product activity/s);
    await page.getByRole('button', {name: 'Analyze files', exact: true}).click();
    await page.getByRole('button', {name: 'Clear files and results'}).click();
    await page.getByRole('button', {name: 'Overview', exact: true}).click();
    assert.equal(await page.locator('#empty-overview').isVisible(), true);
    assert.equal(await page.locator('#contributors').textContent(), '');
    assert.equal(await page.locator('#product-cost-table').textContent(), '');
    assert.equal(await page.locator('#product-breakdown').textContent(), '');
    assert.equal(await page.locator('#itemized-cost-table').textContent(), '');
    assert.equal(await page.locator('#month option').count(), 0);
    await page.getByRole('button', {name: 'Sign out'}).click();
    assert.equal(page.url(), url + '/login');
    assert.equal((await page.request.get(url + '/app.js')).status(), 401);
    assert.deepEqual(requests.filter(([method, address]) => method !== 'GET' || (!address.startsWith(`${url}/`) && !address.startsWith('blob:'))),
      [['POST', url + '/login'], ['POST', url + '/logout']]);
    assert.deepEqual(uncaught, []);
    const disabled = await browser.newContext({javaScriptEnabled: false});
    try {
      const fallback = await disabled.newPage(), observed = [];
      fallback.on('request', request => observed.push(request.url()));
      await fallback.goto(url + '/');
      await fallback.getByLabel('Access code').fill(code);
      await fallback.getByRole('button', {name: 'Sign in'}).click();
      await fallback.waitForLoadState('networkidle');
      // Reveal the form without its normal click handler to exercise the native submit fallback.
      await fallback.locator('[data-panel="analyze"]').evaluate(panel => { panel.hidden = false; });
      await fallback.getByText('Framing and site inputs').click();
      await fallback.locator('#smf-files').setInputFiles(utf8File);
      await fallback.locator('input[name="model"]').setInputFiles(example('mvm-model.json'));
      observed.length = 0;
      await fallback.getByRole('button', {name: 'Analyze in browser'}).click();
      assert.deepEqual(observed, []);
      assert.equal(fallback.url(), url + '/');
      await fallback.goto(url + '/SMF-Workbench.html');
      await fallback.waitForLoadState('networkidle');
      const legacy = fallback.locator('#full-form');
      await fallback.locator('#advanced > summary').click();
      await legacy.locator('input[name="model"]').setInputFiles(example('mvm-model.json'));
      observed.length = 0;
      await legacy.locator('#run-full').click();
      assert.deepEqual(observed, []);
      assert.equal(fallback.url(), url + '/SMF-Workbench.html');
    } finally { await disabled.close(); }
    console.log('Portable ZIP, private login/logout, both capture modes, month and LPAR drilldown, missing charges, CLI parity and data locality passed.');
  } finally {
    if (browser) await browser.close();
    if (server) server.kill();
    rmSync(trial, {recursive: true, force: true});
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
