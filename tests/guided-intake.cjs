/* Exercise guided capture review and in-memory modeling from the default Studio entry point. */
const openTool = require('./studio-navigation.cjs');
const assert = require('node:assert/strict');
const {execFileSync, spawn} = require('node:child_process');
const {mkdtempSync, rmSync, writeFileSync} = require('node:fs');
const {tmpdir} = require('node:os');
const {join, resolve} = require('node:path');
const {chromium} = require('playwright');
const project = resolve(__dirname, '..');
const fixture = path => join(project, path);
const synthetic = ['examples/synthetic70.rdw', 'examples/evidence89.rdw'].map(fixture);
const aliases = fixture('examples/synthetic70-map.csv');
const python = process.env.COST_ANALYZER_TEST_PYTHON || 'python3';
const root = mkdtempSync(join(tmpdir(), 'guided-intake-'));
const run = (...args) => execFileSync(python, args, {cwd: project});
const fromZip = zip => JSON.parse(execFileSync('unzip', ['-p', zip, 'capacity.json']));
const peak = (report, cpc, product) => Number(report.peaks.find(row => row.cpc === cpc && row.product === product)?.peak_msu);

(async () => {
  let server, browser;
  try {
    const site = join(root, 'site');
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
    const origin = `http://127.0.0.1:${port}`;
    browser = await chromium.launch({executablePath: process.env.COST_ANALYZER_TEST_BROWSER, headless: true, args: ['--no-proxy-server']});
    const page = await browser.newPage({viewport: {width: 390, height: 844}});
    const errors = [], downloads = [];
    page.on('pageerror', error => errors.push(error.message));
    page.on('download', download => downloads.push(download.suggestedFilename()));
    page.on('request', request => {
      if (!request.url().startsWith(origin + '/') || request.method() !== 'GET')
        errors.push(request.method() + ' ' + request.url());
    });
    const at = id => page.locator('#' + id);
    const switchView = view => openTool(page, view);
    const map = page.locator('input[name=mapping]');
    const model = page.locator('input[name=model]');
    const confirm = at('proposal-confirm'), attest = at('proposal-attest'), apply = at('proposal-run');
    const product = id => at('proposal-products').getByRole('checkbox', {name: new RegExp(id)});
    async function fits() {
      await page.evaluate(() => document.fonts.ready);
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
        'Horizontal overflow at ' + page.viewportSize().width);
    }
    async function inspect(files, mapping = []) {
      const [chooser] = await Promise.all([page.waitForEvent('filechooser'), at('guided-choose').click()]);
      await chooser.setFiles(files);
      if (mapping.length) {
        await at('guided-manual').click();
        await map.waitFor();
      }
      await map.setInputFiles(mapping);
      assert.equal(await model.inputValue(), '');
      await at('run-analysis').click();
      await at('capture-readiness').waitFor({timeout: 65000});
      await at('site-model-proposal').waitFor();
      assert.equal(await confirm.isChecked(), false);
      assert.equal(await attest.isChecked(), false);
      assert.equal(await apply.isDisabled(), true);
      assert.equal(await at('proposal-advanced').isDisabled(), true);
      await fits();
    }
    async function readiness(counts, registrations) {
      for (const [type, count] of Object.entries(counts)) {
        const row = at('capture-readiness').locator('[data-record="' + type + '"]');
        const summary = row.locator('summary');
        assert.ok(await summary.isVisible(), type);
        const decoded = type === '89-1' ? registrations : count;
        assert.deepEqual((await summary.locator('span').allInnerTexts()).map(text => parseInt(text, 10)),
          [count, decoded], type);
        assert.equal(await summary.locator('strong').last().innerText(), count ? 'Decoded' : 'Missing', type);
      }
    }
    async function selectEligible(ids) {
      await at('proposal-select-all').click();
      for (const id of ids) assert.equal(await product(id).isChecked(), true, id);
      assert.equal(await at('proposal-products').locator(':checked').count(), ids.length);
      assert.equal(await attest.isChecked(), false);
      assert.equal(await confirm.isChecked(), false);
      assert.equal(await apply.isDisabled(), true);
    }
    async function runApproved() {
      await confirm.check();
      await attest.check();
      await apply.click();
      await at('modeled').waitFor({timeout: 90000});
      assert.equal(await model.inputValue(), '');
      await fits();
      await switchView('reports');
      const [download] = await Promise.all([page.waitForEvent('download'), at('zip-download').click()]);
      return fromZip(await download.path());
    }

    await page.goto(origin + '/');
    for (const action of ['import', 'raw'])
      await at('studio').locator('[data-act="' + action + '"]:visible').first().click();
    await at('guided-intake').waitFor();
    await fits();
    await inspect(synthetic, aliases);
    await readiness({'70-1': 48, '89-1': 12, '72-3': 0, '30-2': 0, '30-3': 0}, 8);
    const wlm = at('capture-readiness').locator('[data-record="72-3"]');
    await wlm.locator('summary').click();
    assert.match(await wlm.locator('p').innerText(), /RMF 72-3/);
    assert.deepEqual(await at('proposal-summary').locator('strong').allInnerTexts(), ['2', '3', '1', '4']);
    assert.match(await at('proposal-roster').innerText(), /CPC-A.*DEMOA1.*DM01.*DEMOA2.*DM02.*CPC-B.*DEMOB1.*DM03/s);
    assert.equal(await at('proposal-89-gap').isVisible(), false);
    await selectEligible(['DM000001']);
    const demo = await runApproved();
    assert.equal(peak(demo, 'CPC-A', null), 155);
    assert.equal(peak(demo, 'CPC-A', 'DEMOAPP'), 155);
    assert.equal(peak(demo, 'CPC-B', 'DEMOAPP'), 85);

    await switchView('overview');
    await at('proposal-edit').click();
    assert.equal(await product('DM000001').isChecked(), true);
    assert.equal(await confirm.isChecked(), false);
    assert.equal(await apply.isDisabled(), true);
    await confirm.check();
    assert.equal(await apply.isEnabled(), true);
    await switchView('analyze');
    assert.ok(await at('pricing-details').evaluate(details => details.open));
    await page.locator('[name=historical]').check();
    await switchView('overview');
    assert.ok(!await apply.isVisible() || await apply.isDisabled());
    await switchView('analyze');
    await at('restore-inputs').click();
    await page.locator('#pricing-details summary').click();
    const conflict = join(root, 'conflict.csv');
    writeFileSync(conflict, 'sid,cpc,lpar\nDM01,CPC-A,DEMOA1\nDM02,CPC-A,DEMOA1\nDM03,CPC-B,DEMOB1\n');
    await map.setInputFiles(conflict);
    await switchView('overview');
    assert.equal(await apply.isVisible(), false);
    assert.equal(await confirm.isChecked(), false);
    await switchView('analyze');
    await inspect(synthetic, conflict);
    assert.match(await at('proposal-issues').innerText(), /conflicting SIDs DM01 and DM02/);
    assert.equal(await confirm.isDisabled(), true);
    assert.equal(await at('proposal-save').isDisabled(), true);

    await switchView('analyze');
    await inspect(synthetic[0]);
    assert.match(await at('proposal-89-gap').innerText(), /DM01.*DM02.*DM03/);
    assert.equal(await attest.isDisabled(), true);
    await confirm.check();
    assert.equal(await apply.isEnabled(), true);

    // Advanced analysis receives the approved capacity-only model in the file control.
    await at('proposal-advanced').click();
    await at('configuration-title').waitFor();
    await at('analysis-form').waitFor();
    assert.equal(await at('pricing-details').evaluate(details => details.open), true);
    assert.equal(await model.evaluate(input => input.files[0].name), 'site-model.json');
    const capacity = await model.evaluate(async input => JSON.parse(await input.files[0].text()));
    assert.deepEqual(capacity.products, {});
    assert.deepEqual(Object.values(capacity.cpcs), [['DEMOA1', 'DEMOA2'], ['DEMOB1']]);
    assert.ok(!('registration_extract_complete' in capacity));
    await at('framing').selectOption('rdw');
    assert.equal(await model.inputValue(), '');

    await switchView('analyze');
    // Add out-of-window registrations alongside a capture with all four families.
    const finalInterval = join(root, 'job-final.rdw');
    writeFileSync(finalInterval, run('-c', 'import sys; from test_smf30 import fixture; sys.stdout.buffer.write(fixture(3))'));
    await inspect([fixture('examples/committee.rdw'), fixture('examples/synthetic89.rdw'), finalInterval]);
    await readiness({'70-1': 32, '89-1': 10, '72-3': 96, '30-2': 64, '30-3': 1}, 4);
    await selectEligible(['DM000001']);
    for (const id of ['DMO00000', 'DMO00001']) assert.equal(await product(id).isDisabled(), true);
    await attest.check();
    await at('proposal-select-none').click();
    assert.equal(await product('DM000001').isChecked(), false);
    assert.equal(await attest.isChecked(), false);
    assert.equal(await attest.isDisabled(), true);

    assert.equal(downloads.length, 1);
    assert.ok(downloads.every(name => name.endsWith('.zip')));
    assert.deepEqual(errors, []);
    console.log('Guided Studio intake verified four SMF families, model approval, stale and blocked inputs, and synthetic peaks.');
  } finally {
    await browser?.close();
    server?.kill();
    rmSync(root, {recursive: true, force: true});
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
