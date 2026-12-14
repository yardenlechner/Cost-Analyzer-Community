/* Download a capture-derived model from the private app and replay it in both ordinary entry points. */
const assert = require('node:assert/strict');
const {execFileSync, spawn} = require('node:child_process');
const {mkdtempSync, readFileSync, rmSync, writeFileSync} = require('node:fs');
const {tmpdir} = require('node:os');
const {join, resolve} = require('node:path');
const {chromium} = require('playwright');
const project = resolve(__dirname, '..');
const fixture = path => join(project, path);
const synthetic = ['examples/synthetic70.rdw', 'examples/evidence89.rdw'].map(fixture);
const aliases = fixture('examples/synthetic70-map.csv');
const python = process.env.COST_ANALYZER_TEST_PYTHON || 'python3';
const root = mkdtempSync(join(tmpdir(), 'site-model-proposal-'));
const run = (...args) => execFileSync(python, args, {cwd: project});
const fromZip = zip => JSON.parse(execFileSync('unzip', ['-p', zip, 'capacity.json']));
const expectedPeak = (report, cpc, product) => Number(report.peaks.find(row => row.cpc === cpc && row.product === product)?.peak_msu);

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
    const page = await browser.newPage({acceptDownloads: true, viewport: {width: 390, height: 844}});
    const errors = [], requests = [];
    page.on('pageerror', error => errors.push(error.message));
    page.on('request', req => requests.push(req.url()));
    const grab = async locator => (await Promise.all([page.waitForEvent('download'), locator.click()]))[0];
    const analyze = () => page.getByRole('button', {name: 'Analyze in browser'}).click();
    const mapping = page.locator('input[name="mapping"]'), model = page.locator('input[name="model"]');
    const proposal = page.locator('#site-model-proposal');
    const openAnalyze = () => page.getByRole('button', {name: 'Analyze files', exact: true}).click();
    async function choose(files, map = []) {
      await openAnalyze();
      await page.locator('#smf-files').setInputFiles(files);
      await model.setInputFiles([]);
      await mapping.setInputFiles(map);
      await analyze();
      await proposal.waitFor({state: 'visible', timeout: 65000});
    }
    async function save(label) {
      const dl = await grab(page.locator('#proposal-save'));
      assert.equal(dl.suggestedFilename(), 'site-model.json');
      const path = join(root, label + '.json');
      await dl.saveAs(path);
      return {path, data: JSON.parse(readFileSync(path, 'utf8'))};
    }
    async function replay(path) {
      await page.locator('#proposal-replay').click();
      await model.setInputFiles(path);
      await analyze();
      await page.locator('#modeled').waitFor({state: 'visible', timeout: 65000});
      await page.getByRole('button', {name: 'Reports & export', exact: true}).click();
      return fromZip(await (await grab(page.locator('#zip-download'))).path());
    }
    const selectProduct = id => proposal.getByRole('checkbox', {name: new RegExp('Include .*' + id)});
    await page.goto(origin + '/#overview');
    await page.locator('#modeled').waitFor({state: 'visible', timeout: 65000});
    await choose(synthetic, aliases);
    assert.match(await page.locator('#proposal-map').innerText(), /same CSV/);
    await selectProduct('DM000001').check();
    await page.locator('#proposal-confirm').check();
    await page.locator('#proposal-attest').check();
    const syntheticModel = await save('synthetic');
    assert.deepEqual(syntheticModel.data.cpcs, {'CPC-A': ['DEMOA1','DEMOA2'], 'CPC-B': ['DEMOB1']});
    assert.deepEqual(Object.keys(syntheticModel.data.products), ['DEMOAPP']);
    const simulated = await replay(syntheticModel.path);
    assert.equal(expectedPeak(simulated, 'CPC-A', 'DEMOAPP'), 155);
    assert.equal(expectedPeak(simulated, 'CPC-B', 'DEMOAPP'), 85);
    assert.equal(expectedPeak(simulated, 'CPC-B', null), 107);

    const conflict = join(root, 'conflict.csv');
    writeFileSync(conflict, 'sid,cpc,lpar\nDM01,CPC-A,DEMOA1\nDM02,CPC-A,DEMOA1\nDM03,CPC-B,DEMOB1\n');
    await choose(synthetic, conflict);
    assert.match(await page.locator('#proposal-issues').innerText(), /conflicting SIDs DM01 and DM02/);
    assert.equal(await page.locator('#proposal-save').isDisabled(), true);

    await choose(synthetic, aliases);
    await page.locator('#proposal-confirm').check();
    assert.equal(await page.locator('#proposal-save').isEnabled(), true);
    await page.locator('#proposal-replay').click();
    await mapping.setInputFiles(conflict);
    await openAnalyze();
    assert.equal(await proposal.isVisible(), false);
    assert.equal(await page.locator('#proposal-confirm').isChecked(), false);
    assert.deepEqual(errors, []);
    assert.ok(requests.every(url => url.startsWith(origin + '/')), requests.join('\n'));
    console.log('Aliased synthetic site models saved and replayed in Workbench. Conflicting identities and stale review state are withheld.');
  } finally {
    await browser?.close();
    server?.kill();
    rmSync(root, {recursive: true, force: true});
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
