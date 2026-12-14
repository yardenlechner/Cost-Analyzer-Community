/* Normal binary upload, report ZIP and offline demo acceptance in Chromium. */
const assert = require('node:assert/strict');
const {execFileSync, spawn} = require('node:child_process');
const {mkdtempSync, readFileSync, rmSync} = require('node:fs');
const {tmpdir} = require('node:os');
const {resolve} = require('node:path');
const {pathToFileURL} = require('node:url');
const {chromium} = require('playwright');
process.chdir(resolve(__dirname, '..'));

async function exercise(frame) {
  const select = name => frame.locator('#rollup-' + name);
  const labels = await select('workload').locator('option').allTextContents();
  assert.deepEqual(labels, ['BATCH · ALT · PLEX', 'ONLINE · ALT · PLEX', 'BATCH · POLICY · PLEX', 'ONLINE · POLICY · PLEX']);
  await select('workload').selectOption({label: 'BATCH · POLICY · PLEX'});
  const choose = hour => select('hour').selectOption({label: '2025-01-10 ' + hour + ':00:00'});
  const cells = lpar => frame.locator('#rollup-lpars tr').filter({hasText: lpar}).locator('td').allTextContents();
  const subtotal = () => select('subtotal').textContent();
  const coverage = () => select('coverage').textContent();
  await choose('08');
  assert.equal(await subtotal(), '900 GP seconds · 81.5 million SU');
  assert.equal(await coverage(), '2 of 2 expected LPARs measured');
  assert.deepEqual(await cells('DEMOA2'),
    ['DEMOA2', 'PLEX · SYS2 · DM02 · Partition 2', '2025-01-10 10:00:00', '4', 'Measured', '100', '1.5']);
  await choose('09');
  assert.equal(await subtotal(), '800 GP seconds · 80 million SU');
  assert.equal(await coverage(), '1 of 2 expected LPARs measured · Partial evidence');
  assert.deepEqual((await cells('DEMOA2')).slice(3),
    ['3', 'No matching RMF 72-3 service evidence for every interval', 'Unknown', 'Unknown']);
  await choose('10');
  assert.equal(await subtotal(), '0 GP seconds · 0 million SU');
  assert.equal(await coverage(), '2 of 2 expected LPARs measured');
  assert.deepEqual((await cells('DEMOA2')).slice(4), ['Measured', '0', '0']);
  await choose('11');
  assert.match((await cells('DEMOA2'))[4], /Selected sysplex, policy and workload not observed/);
  await choose('12');
  assert.match((await cells('DEMOA2'))[4], /No matching RMF 70-1 capture/);
  await choose('13');
  assert.match((await cells('DEMOA2'))[4], /Resource consumption unavailable/);
  await choose('08');
  await select('workload').selectOption({label: 'BATCH · ALT · PLEX'});
  assert.equal(await subtotal(), 'Unknown. No measured contribution for this selection.');
}

(async () => {
  const root = mkdtempSync(resolve(tmpdir(), 'ca-workload-rollup-'));
  let browser, server;
  try {
    execFileSync('python', ['examples/make_workload_rollup.py', root],
      {env: {...process.env, PYTHONDONTWRITEBYTECODE:'1'}});
    server = spawn('python', ['-m', 'http.server', '0', '--bind', '127.0.0.1'],
      {env: {...process.env, PYTHONUNBUFFERED:'1'}});
    const port = await new Promise((done, reject) => {
      const timer = setTimeout(() => reject(new Error('HTTP server did not start')), 5000);
      server.stdout.on('data', bytes => {
        const match = String(bytes).match(/port ([0-9]+)/);
        if (match) { clearTimeout(timer); done(match[1]); }
      });
      server.on('error', reject);
    });
    browser = await chromium.launch({executablePath:process.env.COST_ANALYZER_ROLLUP_CHROMIUM,
      headless:true,args:['--no-sandbox','--no-proxy-server']});
    const context = await browser.newContext({acceptDownloads:true});
    const page = await context.newPage();
    await page.goto('http://127.0.0.1:' + port + '/SMF-Workbench.html');
    await page.locator('#files').setInputFiles(resolve(root, 'workload-rollup.rdw'));
    await page.locator('#results').waitFor({state:'visible'});
    await page.locator('#advanced > summary').click();
    await page.locator('#model').setInputFiles(resolve(root,'config.json'));
    await page.locator('#full-form input[name="mapping"]').setInputFiles(resolve(root,'map.csv'));
    await page.locator('#full-form input[name="workload_rollup"]').check();
    await page.locator('#run-full').click();
    await page.locator('#full-links iframe[data-loaded="summary.html"]').waitFor({timeout:45000});
    const frame = page.frameLocator('#full-links iframe');
    await frame.locator('a[href="workload-rollup.html"]').click();
    await page.locator('#full-links iframe[data-loaded="workload-rollup.html"]').waitFor();
    await exercise(frame);
    const download = page.waitForEvent('download');
    await page.locator('#full-links a[download="report.zip"]').click();
    const report = JSON.parse(execFileSync('unzip', ['-p', await (await download).path(), 'workload-rollup.json'],
      {encoding:'utf8'}));
    const [scope] = report.cpcs;
    const batch = scope.workloads.findIndex(item => item.name === 'BATCH' && item.policy === 'POLICY');
    assert.equal(scope.hours[2].observations[batch].known_subtotal_million_su, '81.5');
    assert.equal(scope.hours[3].observations[batch].measured_lpars, 1);
    assert.equal(scope.hours[7].observations[batch].contributions.DEMOA2, null);
    await frame.locator('a[href="summary.html"]').click();
    await page.locator('#full-links iframe[data-loaded="summary.html"]').waitFor();

    await context.setOffline(true);
    let offline = await context.newPage();
    try {
      await offline.goto(pathToFileURL(resolve('Start.html')).href + '#rollup-workload-rollup');
    } catch (error) {
      if (!String(error).includes('ERR_BLOCKED_BY_ADMINISTRATOR')) throw error;
      offline = await context.newPage();
      await offline.setContent(readFileSync('Start.html','utf8'));
      await offline.locator('nav a[href="#rollup-workload-rollup"]').click();
    }
    await exercise(offline.frameLocator('#rollup-workload-rollup'));
    console.log('Cross-LPAR workload selection, partial evidence, measured zero, ZIP and offline demo passed.');
  } finally {
    await browser?.close();
    server?.kill();
    rmSync(root,{recursive:true,force:true});
  }
})().catch(error => { console.error(error); process.exitCode=1; });
