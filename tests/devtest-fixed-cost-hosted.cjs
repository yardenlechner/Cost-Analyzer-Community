/* Actual hosted/portable DevTest monthly cost selection and download, using local Playwright. */
const assert = require('node:assert/strict');
const {mkdtempSync, readFileSync, rmSync} = require('node:fs');
const {spawn, execFileSync} = require('node:child_process');
const {tmpdir} = require('node:os');
const {join, resolve} = require('node:path');
const {chromium} = require('playwright');

const project = resolve(__dirname, '..');
const fileFromZip = (path, name) => execFileSync('unzip', ['-p', path, name]);

(async () => {
  const work = mkdtempSync(join(tmpdir(), 'devtest-fee-hosted-'));
  const path = name => join(work, name);
  let server, browser;
  try {
    execFileSync('python3', ['examples/make_tfp_usage_demo.py', work, '--devtest-fixed-cost'], {cwd:project});
    for (const priced of [false, true]) {
      execFileSync('python3', ['cost_analyzer.py', path('tfp-usage.rdw'), '--model', path('tfp-usage.json'),
        '--map', path('tfp-usage.csv'), '--out', path(priced ? 'priced.zip' : 'masked.zip'),
        ...(priced ? ['--show-prices'] : [])], {cwd:project});
    }
    server = spawn('python3', ['-m', 'http.server', '0', '--bind', '127.0.0.1'], {
      cwd:project, env:{...process.env, PYTHONUNBUFFERED:'1'}
    });
    const port = await new Promise((accept, reject) => {
      const timeout = setTimeout(() => reject(Error('Local HTTP server did not start')), 8000);
      server.stdout.on('data', data => {
        const match = String(data).match(/port (\d+)/);
        if (match) { clearTimeout(timeout); accept(match[1]); }
      });
      server.on('error', reject);
    });
    browser = await chromium.launch({executablePath:process.env.COST_ANALYZER_TFP_CHROMIUM,
      headless:true, args:['--no-proxy-server']});
    const page = await browser.newPage({acceptDownloads:true});
    const origin = 'http://127.0.0.1:'+port;
    const download = async locator => {
      const wait = page.waitForEvent('download', {timeout:8000});
      await locator.click();
      const item = await wait;
      return {name:item.suggestedFilename(), path:await item.path()};
    };
    async function verify(frame, priced) {
      await frame.locator('#tfp-monthly tbody tr').first().waitFor({state:'visible'});
      const cost = frame.locator('#tfp-cost-month');
      const known = frame.locator('#tfp-monthly tbody tr:nth-child(2) td:nth-child(6)');
      assert.equal(await known.textContent(), '38');
      if (priced) {
        assert.match(await cost.textContent(), /2025-01 · 1250\.75 USD.*2025-02 exclusive/);
      } else {
        assert.equal(await cost.count(), 0);
      }
      await frame.locator('#tfp-month').selectOption('2025-02');
      assert.equal(await known.textContent(), '0');
      if (priced) {
        assert.match(await cost.textContent(), /2025-02 · 1375\.20 USD.*2025-03 exclusive/);
      }
      const file = await download(frame.locator('a[download="tfp-monthly.csv"]'));
      assert.equal(file.name, 'tfp-monthly.csv');
      assert.deepEqual(readFileSync(file.path), fileFromZip(path(priced ? 'priced.zip' : 'masked.zip'), file.name));
    }
    await page.goto(origin+'/SMF-Workbench.html');
    await page.locator('#files').setInputFiles(path('tfp-usage.rdw'));
    await page.locator('#results').waitFor({state:'visible'});
    await page.locator('#advanced > summary').click();
    await page.locator('#model').setInputFiles(path('tfp-usage.json'));
    await page.locator('#full-form input[name="mapping"]').setInputFiles(path('tfp-usage.csv'));
    const frame = page.frameLocator('#full-links iframe');
    for (const priced of [false, true, false]) {
      await page.locator('#full-form input[name="show_prices"]').setChecked(priced);
      await page.locator('#run-full').click();
      await page.locator('#full-links iframe[data-loaded="summary.html"]').waitFor({timeout:45000});
      await frame.locator('a[href="tfp-monthly.html"]').click();
      await page.locator('#full-links iframe[data-loaded="tfp-monthly.html"]').waitFor();
      await verify(frame, priced);
      const exported = await download(page.locator('#full-links a[download="report.zip"]'));
      assert.equal(exported.name, 'report.zip');
      for (const name of ['tfp-monthly.json', 'tfp-monthly.csv', 'tfp-hourly.csv']) {
        assert.deepEqual(fileFromZip(exported.path, name), fileFromZip(path(priced ? 'priced.zip' : 'masked.zip'), name));
      }
    }
    await page.goto(origin+'/Start.html#devtest-fee-tfp-monthly');
    await verify(page.frameLocator('#devtest-fee-tfp-monthly'), true);
    console.log('CLI, hosted mask-to-price-to-mask, real archive and CSV downloads, and portable DevTest selection passed.');
  } finally {
    await browser?.close();
    server?.kill();
    rmSync(work, {recursive:true, force:true});
  }
})().catch(error => { console.error(error); process.exitCode=1; });
