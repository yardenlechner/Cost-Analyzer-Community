/* Browser acceptance through the hosted build's standard Overview and upload form. */
const openTool = require('./studio-navigation.cjs');
const assert = require('node:assert/strict');
const {execFileSync, spawn} = require('node:child_process');
const {mkdtempSync, rmSync, readFileSync} = require('node:fs');
const {tmpdir} = require('node:os');
const {join, resolve} = require('node:path');
const {chromium} = require('playwright');

const project = resolve(__dirname, '..');
const python = process.env.COST_ANALYZER_TEST_PYTHON || 'python3';
const root = mkdtempSync(join(tmpdir(), 'site-wlm-removal-'));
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
    const download = async selector => {
      const pending = page.waitForEvent('download');
      await at(selector).click();
      return (await pending).path();
    };
    await page.goto(`http://127.0.0.1:${port}/#overview`);
    await wait(page, '#product-breakdown', 'DEMO-REGISTERED');
    const frame = page.frameLocator('#removal-frame');
    const preview = lpar => page.getByRole('button', {name: 'Preview removal · BATCH · ' + lpar + ' · PLEX · POLICY'});
    const row = (table, index) => frame.locator('#wlm-removal-' + table + ' tbody tr').nth(index).locator('td').allTextContents();
    for (const gap of [false, true]) {
      const dir = join(root, gap ? 'gap' : 'complete');
      const file = suffix => join(dir, 'lpar-removal-' + suffix);
      run('examples/make_lpar_removal.py', dir, ...(gap ? ['--gap', 'selected-after'] : []));
      await openTool(page, 'analyze');
      await at('#smf-files').setInputFiles(file('capture.rdw'));
      await at('[name=model]').setInputFiles(file('model.json'));
      await at('[name=mapping]').setInputFiles(file('sid-map.csv'));
      if (!(await at('#pricing-details').evaluate(el => el.open))) await at('#pricing-details summary').click();
      await at('[name=workload_rollup]').check();
      await at('#run-analysis').click();
      await at('#cancel-run').waitFor({state:'hidden', timeout:65000});
      await wait(page, '#source-name', 'lpar-removal-capture.rdw');
      await openTool(page, 'reports');
      const original = readFileSync(await download('#zip-download'));
      await openTool(page, 'analyze');
      await at('[name=mapping]').setInputFiles([]);
      await openTool(page, 'overview');
      await at('#scope').selectOption({label: 'SHARED-SCOPE'});
      await at('#hour').selectOption('2025-01-10T11:00:00');
      await at('#open-wlm').click();
      assert.ok(!await at('#removal-enable').isChecked());
      await at('#removal-enable').check();
      assert.ok(await preview('DEMOA2').isVisible());
      await preview('DEMOA1').click();
      await frame.locator('#wlm-removal-windows').waitFor({timeout:65000});
      assert.deepEqual((await row('windows', 0)).slice(2), ['3','1','4','4','4','4','80','60','95','75']);
      assert.deepEqual((await row('windows', 1)).slice(6), gap ?
        ['3','4','—','52.5','—','86.25'] : ['4','4','72.5','52.5','106.25','86.25']);
      assert.deepEqual((await row('hours', 4)).slice(2,5), gap ? ['unmeasured period','—','—'] : ['measured','0','0']);
      const pending = page.waitForEvent('download');
      const name = 'wlm-workload-removal-input.json';
      await frame.locator('a[download="' + name + '"]').click();
      const replay = readFileSync(await (await pending).path());
      const zip = join(dir, 'cli.zip');
      run('cost_analyzer.py', file('capture.rdw'), '--model', file('model.json'), '--map', file('sid-map.csv'),
        '--wlm-workload-removal', 'examples/wlm-workload-removal-plan.json', '--out', zip);
      assert.deepEqual(replay, execFileSync('unzip', ['-p', zip, name]));
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      if (!gap) {
        await at('#removal-back').click();
        assert.equal(await at('#removal-frame').getAttribute('srcdoc'), null);
        await preview('DEMOA2').click();
        await frame.locator('#wlm-removal-windows').waitFor({timeout:65000});
        assert.match(await frame.locator('h1 + p').innerText(), /DEMOA2.*BATCH/s);
        assert.deepEqual((await row('hours', 3)).slice(2,4), ['measured','40/3']);
      }
      await at('#hour').selectOption('2025-01-10T12:00:00');
      assert.equal(await at('#removal-frame').getAttribute('srcdoc'), null);
      await at('#open-wlm').click();
      await at('#removal-enable').check();
      assert.equal(await preview('DEMOA1').count(), gap ? 0 : 1);
      await openTool(page, 'reports');
      assert.deepEqual(readFileSync(await download('#zip-download')), original);
      assert.doesNotMatch(readFileSync(await download('#usage-download'), 'utf8'), /BATCH|ONLINE|scenario_sha256/);
      await openTool(page, 'overview');
      await at('#saved-report').setInputFiles(zip);
      await wait(page, '#source-detail', 'Usage only');
      assert.ok(await at('#removal-enable').isHidden());
      assert.equal(await at('#wlm-table').textContent(), '');
    }
    assert.deepEqual(errors, []);
    console.log('WLM removal by row, gap coverage, CLI replay and original report verified.');
  } finally {
    if (browser) await browser.close();
    if (server) server.kill();
    rmSync(root, {recursive: true, force: true});
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
