/* Optional actual Chromium download check. Requires a local Playwright install. */
const assert = require('node:assert/strict');
const {mkdtempSync, readFileSync, rmSync} = require('node:fs');
const {spawn, execFileSync} = require('node:child_process');
const {tmpdir} = require('node:os');
const {join, resolve} = require('node:path');
const {chromium} = require('playwright');

const project = resolve(__dirname, '..');

async function verifyUsage(page, frame, expected) {
  await frame.locator('#tfp-monthly tbody tr').first().waitFor({state:'visible'});
  const values = () => frame.locator('#tfp-monthly tbody tr td:nth-child(6)').allTextContents();
  assert.deepEqual(await values(), ['48', '38', '8']);
  await frame.locator('#tfp-month').selectOption('2025-02');
  assert.deepEqual(await values(), ['48', '0', '8']);
  assert.match(await frame.locator('#tfp-period').textContent(), /Day-2 usage period.*2025-02-02/);
  const exported = page.waitForEvent('download', {timeout:8000});
  await frame.locator('a[download="tfp-monthly.csv"]').click();
  const download = await exported;
  assert.equal(download.suggestedFilename(), 'tfp-monthly.csv');
  assert.deepEqual(readFileSync(await download.path()), expected);
}

(async () => {
  const work = mkdtempSync(join(tmpdir(), 'tfp-hosted-'));
  const filepath = name => join(work, name);
  let server, browser;
  try {
    execFileSync('python3', ['examples/make_tfp_usage_demo.py',work], {cwd:project});
    execFileSync('python3', ['cost_analyzer.py',filepath('tfp-usage.rdw'),
      '--model',filepath('tfp-usage.json'),'--map',filepath('tfp-usage.csv'),
      '--out',filepath('report.zip')], {cwd:project});
    const expected = execFileSync('unzip',['-p', filepath('report.zip'),'tfp-monthly.csv']);
    server = spawn('python3', ['-m','http.server','0','--bind','127.0.0.1'], {
      cwd:project, env:{...process.env,PYTHONUNBUFFERED:'1'}
    });
    const port = await new Promise((resolve,reject)=>{
      const timeout = setTimeout(()=>reject(new Error('Local HTTP server did not start')),8000);
      server.stdout.on('data',data=>{
        const match=String(data).match(/port ([0-9]+)/);
        if(match){clearTimeout(timeout);resolve(match[1]);}
      });
      server.on('error',reject);
    });
    browser = await chromium.launch({executablePath:process.env.COST_ANALYZER_TFP_CHROMIUM,
      headless:true,args:['--no-proxy-server']});
    const page=await browser.newPage({acceptDownloads:true});
    const origin='http://127.0.0.1:'+port;
    await page.goto(origin+'/SMF-Workbench.html');
    await page.locator('#files').setInputFiles(filepath('tfp-usage.rdw'));
    await page.locator('#results').waitFor({state:'visible'});
    await page.locator('#advanced > summary').click();
    await page.locator('#model').setInputFiles(filepath('tfp-usage.json'));
    await page.locator('#full-form input[name="mapping"]').setInputFiles(filepath('tfp-usage.csv'));
    await page.locator('#run-full').click();
    const frame = page.frameLocator('#full-links iframe');
    await page.locator('#full-links iframe[data-loaded="summary.html"]').waitFor({timeout:45000});
    await frame.locator('a[href="tfp-monthly.html"]').click();
    await page.locator('#full-links iframe[data-loaded="tfp-monthly.html"]').waitFor();
    await verifyUsage(page,frame,expected);
    await frame.locator('a[href="summary.html"]').click();
    await page.locator('#full-links iframe[data-loaded="summary.html"]').waitFor();
    await page.goto(origin+'/Start.html#tfp-tfp-monthly');
    await verifyUsage(page,page.frameLocator('#tfp-tfp-monthly'),expected);
    console.log('CLI, hosted Workbench, and Start.html reported matching TFP monthly CSV data.');
  } finally {
    await browser?.close();
    server?.kill();
    rmSync(work,{recursive:true,force:true});
  }
})().catch(error=>{console.error(error);process.exitCode=1;});
