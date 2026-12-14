/* Optional normal upload and offline report acceptance with Playwright + Chromium. */
const assert = require('node:assert/strict');
const {execFileSync, spawn} = require('node:child_process');
const {mkdtempSync, readFileSync, rmSync} = require('node:fs');
const {tmpdir} = require('node:os');
const {resolve} = require('node:path');
const {pathToFileURL} = require('node:url');
const {chromium} = require('playwright');
process.chdir(resolve(__dirname, '..'));

async function rows(panel, view) {
  const details = panel.locator('details[data-view="' + view + '"]');
  if (!await details.evaluate(el => el.open)) await details.locator('summary').click();
  return details.locator('tbody tr').evaluateAll(entries =>
    entries.map(row => Array.from(row.cells, cell => cell.textContent)));
}
async function openHour(frame, index) {
  await frame.locator('button[data-hour="' + index + '"]').click();
  const panel = frame.locator('#hour-' + index);
  assert.equal(await panel.evaluate(el => el.open), true);
  return panel;
}

(async () => {
  const root = mkdtempSync(resolve(tmpdir(), 'ca-workloads-'));
  const capture = resolve(root, 'overlap.rdw');
  let browser, server;
  try {
    execFileSync('python', ['-c', 'from pathlib import Path; from test_workload_breakdowns import discriminator; import sys; discriminator(Path(sys.argv[1]))', capture],
      {env: {...process.env, PYTHONDONTWRITEBYTECODE: '1'}});
    server = spawn('python', ['-m', 'http.server', '0', '--bind', '127.0.0.1'],
      {env: {...process.env, PYTHONUNBUFFERED: '1'}});
    const port = await new Promise((accept, reject) => {
      const timeout = setTimeout(() => reject(new Error('HTTP server did not start')), 5000);
      server.stdout.on('data', data => {
        const match = String(data).match(/port ([0-9]+)/);
        if (match) { clearTimeout(timeout); accept(match[1]); }
      });
      server.on('error', reject);
    });
    browser = await chromium.launch({executablePath: process.env.COST_ANALYZER_WORKLOAD_CHROMIUM,
      headless: true, args: ['--no-sandbox', '--no-proxy-server']});
    const context = await browser.newContext({acceptDownloads: true});
    const page = await context.newPage();
    const origin = 'http://127.0.0.1:' + port;
    await page.goto(origin + '/SMF-Workbench.html');
    await page.locator('#files').setInputFiles(capture);
    await page.locator('#results').waitFor({state: 'visible'});
    await page.locator('#advanced > summary').click();
    await page.locator('#model').setInputFiles(resolve('examples/committee-model.json'));
    await page.locator('#full-form input[name="mapping"]').setInputFiles(resolve('examples/committee-job-map.csv'));
    await page.locator('#full-form input[name="derive_profiles"]').check();
    await page.locator('#run-full').click();
    await page.locator('#full-links iframe[data-loaded="summary.html"]').waitFor({timeout: 45000});
    const report = page.frameLocator('#full-links iframe');
    await report.locator('a[href="gp-control.html"]').click();
    await page.locator('#full-links iframe[data-loaded="gp-control.html"]').waitFor();
    const panel = await openHour(report, 1);
    assert.match(await panel.textContent(), /Writer-local hour 2025-01-10T08:00:00 · 4 matched RMF intervals/);
    assert.deepEqual((await rows(panel, 'workload-name'))[0].slice(0, 4), ['SHARED', 'CLASSIFY', '100', '15']);
    assert.deepEqual((await rows(panel, 'service-class'))[0].slice(0, 5), ['AUX', 'CLASSIFY', 'SHARED', '60', '9']);
    assert.deepEqual(await rows(panel, 'report-class'), [
      ['AUX', 'CLASSIFY', '100', '15', '4 of 4'], ['ZERORPT', 'CLASSIFY', '0', '0', '4 of 4']]);
    const unknown = await openHour(report, 8);
    assert.match(await unknown.textContent(), /Dispatch comparison unavailable/);
    assert.equal((await rows(unknown, 'service-class'))[0].at(-1), '—');

    const download = page.waitForEvent('download');
    await page.locator('#full-links a[download="report.zip"]').click();
    const zip = await (await download).path();
    const data = JSON.parse(execFileSync('unzip', ['-p', zip, 'gp-control.json'], {encoding: 'utf8'}));
    const first = data.hours[0];
    assert.deepEqual([first.captured_gp_seconds, first.dispatch_gp_seconds, first.total_dispatch_gp_seconds, first.difference_seconds],
      ['120', '500', '508', '380']);
    await report.locator('a[href="summary.html"]').click();
    await page.locator('#full-links iframe[data-loaded="summary.html"]').waitFor();

    // No server/resource requests needed for the bundled GP page.
    await context.setOffline(true);
    let offlinePage = await context.newPage();
    try {
      await offlinePage.goto(pathToFileURL(resolve('Start.html')).href + '#one-gp-control');
    } catch (error) {
      if (!String(error).includes('ERR_BLOCKED_BY_ADMINISTRATOR')) throw error;
      // Some managed Chromium installations block file: navigation. Load the
      // exact checked-in standalone bytes with the browser still offline.
      offlinePage = await context.newPage();
      await offlinePage.setContent(readFileSync('Start.html', 'utf8'));
      await offlinePage.locator('nav a[href="#one-gp-control"]').click();
    }
    const demo = offlinePage.frameLocator('#one-gp-control');
    const observed = await openHour(demo, 3);
    assert.deepEqual(await rows(observed, 'report-class'), [['OVERLAP', 'POLICY', '800', '80', '4 of 4']]);
    assert.deepEqual(await observed.locator(':scope > .scroll tbody tr').first().locator('td').allTextContents(),
      ['Effective dispatch (EDT)', '1000', '100', '-200', '-20', '120']);
    console.log('Normal upload, linked GP breakdowns, ZIP evidence and offline GP drill-down passed.');
  } finally {
    await browser?.close();
    server?.kill();
    rmSync(root, {recursive: true, force: true});
  }
})().catch(error => {console.error(error); process.exitCode = 1;});
