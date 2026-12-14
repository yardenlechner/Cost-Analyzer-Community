/* Actual hosted uploads, download agreement and portable Start navigation. */
const assert = require('node:assert/strict');
const {execFileSync, spawn} = require('node:child_process');
const {mkdtempSync, readFileSync, rmSync} = require('node:fs');
const {tmpdir} = require('node:os');
const {join, resolve} = require('node:path');
const {chromium} = require('playwright');

const project = resolve(__dirname, '..');
const report = 'monthly-usage-efficiency';
const unzip = (path, member) => execFileSync('unzip', ['-p',path,member], {maxBuffer:32*1024*1024});
async function download(page, link) {
  const [result] = await Promise.all([page.waitForEvent('download'),link.click()]);
  return result;
}

(async () => {
  const dir = mkdtempSync(join(tmpdir(), 'ca-efficiency-hosted-'));
  const local = name => join(dir,name);
  let browser, server;
  try {
    execFileSync('python3', ['examples/make_monthly_usage_efficiency_demo.py',dir], {cwd:project});
    const zip = local('cli.zip');
    execFileSync('python3', ['cost_analyzer.py',local('efficiency.rdw'),'--model',local('efficiency.json'),
      '--map',local('efficiency.csv'),'--monthly-usage-efficiency','--out',zip], {cwd:project});
    server = spawn('python3', ['-m','http.server','0','--bind','127.0.0.1'],
      {cwd:project,env:{...process.env,PYTHONUNBUFFERED:'1'}});
    const port = await new Promise((resolve,reject) => {
      const watchdog = setTimeout(() => reject(new Error('Local report server did not start')),8000);
      server.stdout.on('data',chunk => {
        const match = String(chunk).match(/port ([0-9]+)/);
        if (match) {clearTimeout(watchdog); resolve(match[1]);}
      });
      server.on('error',reject);
    });
    browser = await chromium.launch({executablePath:process.env.COST_ANALYZER_TEST_BROWSER,
      headless:true,args:['--no-proxy-server']});
    const page = await browser.newPage({acceptDownloads:true});
    const url = name => 'http://127.0.0.1:'+port+'/'+name;
    await page.goto(url('SMF-Workbench.html'));
    await page.locator('#files').setInputFiles(local('efficiency.rdw'));
    await page.locator('#results').waitFor({state:'visible'});
    await page.locator('#advanced > summary').click();
    await page.locator('#model').setInputFiles(local('efficiency.json'));
    await page.locator('#full-form input[name=mapping]').setInputFiles(local('efficiency.csv'));
    await page.locator('#full-form input[name=monthly_usage_efficiency]').check();
    await page.locator('#run-full').click();
    const frame = page.frameLocator('#full-links iframe');
    await page.locator('#full-links iframe[data-loaded="summary.html"]').waitFor({timeout:65000});
    await frame.getByRole('link',{name:'Monthly usage efficiency'}).click();
    await frame.getByRole('heading',{name:'Monthly usage efficiency',exact:true}).waitFor();
    assert.deepEqual(await frame.locator('#efficiency-months tbody tr:first-child td').allTextContents()
      .then(row=>row.slice(6,9)),['40','100','0.4']);
    assert.match(await frame.locator('#efficiency-months').textContent(),/1\.5.*above 1, diagnostic/s);
    assert.match(await frame.locator('#efficiency-months').textContent(),/Complete, but raw R4HA peak is zero/);
    const csv = await download(page,frame.locator('#efficiency-csv'));
    assert.equal(csv.suggestedFilename(),report+'.csv');
    assert.deepEqual(readFileSync(await csv.path()),unzip(zip,report+'.csv'));
    const archive = await download(page,page.locator('#full-links a[download="report.zip"]'));
    for(const ext of ['json','csv']) assert.deepEqual(unzip(await archive.path(),report+'.'+ext),unzip(zip,report+'.'+ext));
    const offlineRoute = 'usage-efficiency-'+report;
    await page.goto(url('Start.html#usage-efficiency-summary'));
    await page.frameLocator('#usage-efficiency-summary').getByRole('link',{name:'Monthly usage efficiency'}).click();
    const offline = page.frameLocator('#'+offlineRoute);
    await offline.getByRole('heading',{name:'Monthly usage efficiency',exact:true}).waitFor();
    const paired = offline.locator('#efficiency-months tbody tr:first-child');
    const summary = paired.locator('summary');
    await summary.click();
    assert.equal(await summary.textContent(),'Partial, paired hours only');
    assert.match(await paired.locator('details').textContent(),/Ratio: 0\.4/);
    const demo = await download(page,offline.locator('#efficiency-csv'));
    assert.ok(readFileSync(await demo.path(),'utf8').includes('paired_hours_only'));
    await offline.getByRole('link',{name:'Capacity report',exact:true}).click();
    await page.waitForURL('**/Start.html#usage-efficiency-summary');
    console.log('Hosted raw uploads, exact downloads and portable ratio view verified.');
  } finally {
    await browser?.close();
    server?.kill();
    rmSync(dir,{recursive:true,force:true});
  }
})().catch(error => {console.error(error);process.exitCode=1;});
