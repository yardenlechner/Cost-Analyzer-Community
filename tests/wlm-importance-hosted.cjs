/* Normal upload, hosted ZIP/hourly CSV, and offline Importance drill-down. */
const assert = require('node:assert/strict');
const {execFileSync, spawn} = require('node:child_process');
const {mkdtempSync, readFileSync, rmSync} = require('node:fs');
const {tmpdir} = require('node:os');
const {resolve} = require('node:path');
const {chromium} = require('playwright');
process.chdir(resolve(__dirname, '..'));

async function download(page, link, name) {
  const pending = page.waitForEvent('download', {timeout:8000});
  await link.click();
  const file = await pending;
  assert.equal(file.suggestedFilename(), name);
  return file.path();
}

async function visitHour(page, frame, bytes) {
  await frame.locator('button[data-hour="1"]').click();
  const panel = frame.locator('#hour-1');
  assert.match(await panel.textContent(), /Writer-local hour 2025-01-10T08:00:00 · 4 matched RMF intervals/);
  const view = panel.locator('[data-view="importance"]');
  await view.getByText('WLM Importance', {exact:true}).click();
  const rows = await view.locator('tbody tr').evaluateAll(entries =>
    entries.map(row => Array.from(row.cells, cell => cell.textContent)));
  assert.deepEqual(rows.map(row => row.slice(0, 4)), [
    ['0 (raw)', 'CLASSIFY', '60', '9'], ['1', 'CLASSIFY', '9', '1.2'], ['4', 'CLASSIFY', '31', '4.8'],
    ['5', 'CLASSIFY', '0', '0'], ['Unknown', 'CLASSIFY', '20', '3'], ['Captured total', '—', '120', '18']]);
  assert.match(rows[4].at(-1), /Missing goal metadata/);
  assert.match(await view.textContent(), /not the difference between dispatch and capture/);
  const hourly = await download(page, view.getByRole('link', {name:/Download this hour/}), 'gp-importance-hour.csv');
  assert.deepEqual(readFileSync(hourly), bytes);
}

(async () => {
  const temp = mkdtempSync(resolve(tmpdir(), 'ca-wlm-importance-'));
  const rdw = resolve(temp, 'importance.rdw');
  const cliZip = resolve(temp, 'cli.zip');
  const paths = {model:resolve('examples/committee-model.json'), mapping:resolve('examples/committee-job-map.csv')};
  const zipBytes = (file, member) => execFileSync('unzip', ['-p', file, member]);
  let browser, server;
  try {
    const env = {...process.env, PYTHONDONTWRITEBYTECODE:'1'};
    execFileSync('python3', ['examples/make_wlm_importance.py', rdw], {env});
    execFileSync('python3', ['cost_analyzer.py', rdw, '--model', paths.model, '--map', paths.mapping,
      '--derive-profiles', '--out', cliZip], {env});
    const all = zipBytes(cliZip, 'gp-importance.csv');
    const first = Buffer.from(all.toString('utf8').split('\n').slice(0, 6).join('\n') + '\n');
    server = spawn('python3', ['-m', 'http.server', '0', '--bind', '127.0.0.1'],
      {env:{...env, PYTHONUNBUFFERED:'1'}});
    const port = await new Promise((accept, reject) => {
      const timeout = setTimeout(() => reject(new Error('HTTP server did not start')), 5000);
      server.stdout.on('data', data => {
        const match = String(data).match(/port ([0-9]+)/);
        if (match) { clearTimeout(timeout); accept(match[1]); }
      });
      server.on('error', reject);
    });
    browser = await chromium.launch({executablePath:process.env.COST_ANALYZER_WORKLOAD_CHROMIUM,
      headless:true, args:['--no-sandbox', '--no-proxy-server']});
    const context = await browser.newContext({acceptDownloads:true});
    const page = await context.newPage();
    await page.goto('http://127.0.0.1:' + port + '/SMF-Workbench.html');
    await page.locator('#files').setInputFiles(rdw);
    await page.locator('#results').waitFor({state:'visible'});
    await page.locator('#advanced > summary').click();
    for (const [field, path] of Object.entries(paths)) {
      await page.locator(`#full-form input[name="${field}"]`).setInputFiles(path);
    }
    await page.locator('#full-form input[name="derive_profiles"]').check();
    await page.locator('#run-full').click();
    await page.locator('#full-links iframe[data-loaded="summary.html"]').waitFor({timeout:45000});
    const frame = page.frameLocator('#full-links iframe');
    await frame.locator('a[href="gp-control.html"]').click();
    await page.locator('#full-links iframe[data-loaded="gp-control.html"]').waitFor();
    await visitHour(page, frame, first);
    const zip = await download(page, page.locator('#full-links a[download="report.zip"]'), 'report.zip');
    assert.deepEqual(zipBytes(zip, 'gp-importance.csv'), all);
    assert.deepEqual(zipBytes(zip, 'gp-control.json'), zipBytes(cliZip, 'gp-control.json'));

    await context.setOffline(true);
    const offline = await context.newPage();
    await offline.setContent(readFileSync('Start.html', 'utf8'));
    await offline.locator('nav a[href="#wlm-importance-gp-control"]').click();
    await visitHour(offline, offline.frameLocator('#wlm-importance-gp-control'), first);
    console.log('Actual hosted and offline Importance downloads match the normal CLI and preserved service basis.');
  } finally {
    await browser?.close();
    server?.kill();
    rmSync(temp, {recursive:true, force:true});
  }
})().catch(error => {console.error(error);process.exitCode = 1;});
