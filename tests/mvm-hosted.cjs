/* Optional end-to-end check with a local Playwright install and Chromium. */
const assert = require('node:assert/strict');
const {mkdtempSync, readFileSync, rmSync} = require('node:fs');
const {chromium} = require('playwright');
const {execFileSync, spawn} = require('node:child_process');
const {join, resolve} = require('node:path');
const {tmpdir} = require('node:os');

const project = resolve(__dirname, '..');
const file = name => resolve(project, 'examples', name);

async function verifyExport(page, frame) {
  await frame.locator('[data-view="monthly"]').click();
  const body = frame.locator('#mvmReport tbody tr');
  await body.first().waitFor({state:'visible'});
  assert.equal(await body.count(), 3);
  assert.deepEqual(await body.first().locator('td').allTextContents().then(row=>row.slice(0,5)), [
    'CPC-A', 'DEMO FAMILY', 'Family total', '—', '155 [1]'
  ]);
  assert.equal(await frame.locator('#mvmScope').textContent(), 'Site-local calendar usage month 2025-01 · CPCs: CPC-A');

  const exported = page.waitForEvent('download', {timeout:8000});
  await frame.locator('#mvmCsv').click();
  const download = await exported;
  assert.equal(download.suggestedFilename(), 'mvm-summary-2025-01.csv');
  const bytes = readFileSync(await download.path());
  assert.deepEqual([...bytes.subarray(0,3)], [0xef,0xbb,0xbf]);
  const lines = bytes.subarray(3).toString('utf8').split('\r\n');
  assert.equal(lines.length,5); // header, family and two versions, final CRLF
  assert.ok(lines[0].startsWith('"Site-local calendar usage month","Clock basis","Basis"'));
  assert.match(lines[1], /"CPC-A","DEMO FAMILY","Family total","","155 \[1\]"/);
  assert.match(lines[2], /"Version","DEMO-REGISTERED","155 \[1\]"/);
  assert.match(lines[3], /"Version","DEMO-DECLARED","100 \[1\]"/);
  assert.ok(lines.slice(1,-1).every(row=>!row.includes('"CPC-B"')));
  // The same preview also supports the existing data: chart export.
  const image = page.waitForEvent('download', {timeout:8000});
  await frame.locator('#monthPng').click();
  const png = await image;
  assert.equal(png.suggestedFilename(), 'first-peak-2025-01.png');
  assert.deepEqual([...readFileSync(await png.path()).subarray(0,8)], [137,80,78,71,13,10,26,10]);
}

async function verifyBoundary(page, frame, expected) {
  await frame.locator('[data-view="monthly"]').click();
  const rows = frame.locator('#mvmReport tbody tr');
  await rows.first().waitFor({state:'visible'});
  assert.equal(await rows.count(),3);
  assert.deepEqual(await rows.first().locator('td').allTextContents().then(row=>row.slice(4,10)),
    ['250 [1]','2024-02-01 20:00:00','155 [1]','2024-02-01 23:00:00','2','744']);
  assert.match(await frame.locator('#mvmPeriod').textContent(), /2024-01-02 00:00:00 inclusive.*2024-02-02 00:00:00 exclusive/);

  async function exportSelection(name, reference) {
    const [download] = await Promise.all([
      page.waitForEvent('download',{timeout:10000}), frame.locator('#mvmCsv').click()
    ]);
    assert.equal(download.suggestedFilename(),name);
    assert.deepEqual(readFileSync(await download.path()),reference);
  }
  await exportSelection('mvm-summary-2024-01.csv',expected.jan);
  await frame.locator('#monthCpcs input[value="CPC-A"]').uncheck();
  await frame.getByText('CPC-B · Not opted in for 2024-01 · Configured usage months: 2024-02',{exact:true}).waitFor();
  assert.equal(await frame.locator('#mvmCsv').isDisabled(),true);
  assert.equal(await frame.locator('#mvmPeriod').isVisible(),true);
  assert.match(await frame.locator('#mvmRosterStatus').textContent(), /not effective/);
  await frame.locator('#usageMonth').selectOption('2024-02');
  await frame.getByText('CPC-B · Opted in for 2024-02 · Configured usage months: 2024-02',{exact:true}).waitFor();
  assert.match(await frame.locator('#mvmPeriod').textContent(), /2024-02-02 00:00:00 inclusive.*2024-03-02 00:00:00 exclusive/);
  assert.deepEqual(await rows.first().locator('td').allTextContents().then(row=>row.slice(4,10)),
    ['90 [1]','2024-02-02 00:00:00','0 [1]','2024-02-02 01:00:00','2','696']);
  await exportSelection('mvm-summary-2024-02.csv',expected.febB);
}

(async () => {
  const temp = mkdtempSync(join(tmpdir(), 'mvm-usage-hosted-'));
  const source = name => join(temp,name);
  const server = spawn('python3', ['-m','http.server','0','--bind','127.0.0.1'], {
    cwd:project, env:{...process.env,PYTHONUNBUFFERED:'1'}
  });
  let browser;
  try {
    const port = await new Promise((resolve,reject)=>{
      const timeout=setTimeout(()=>reject(new Error('Local HTTP server did not start')),5000);
      server.stdout.on('data',chunk=>{
        const match=String(chunk).match(/port ([0-9]+)/);
        if(match){clearTimeout(timeout);resolve(match[1]);}
      });
      server.on('error',reject);
    });
    const executablePath = process.env.COST_ANALYZER_MVM_CHROMIUM;
    browser = await chromium.launch({executablePath, headless:true, args:['--no-proxy-server']});
    const page=await browser.newPage({acceptDownloads:true});
    const origin='http://127.0.0.1:'+port;
    await page.goto(origin+'/SMF-Workbench.html');
    await page.locator('#files').setInputFiles([file('synthetic70.rdw'),file('evidence89.rdw')]);
    await page.locator('#results').waitFor({state:'visible'});
    await page.locator('#advanced > summary').click();
    await page.locator('#model').setInputFiles(file('mvm-model.json'));
    await page.locator('#full-form input[name="mapping"]').setInputFiles(file('synthetic70-map.csv'));
    await page.locator('#run-full').click();
    const preview = page.locator('#full-links iframe');
    await page.locator('#full-links iframe[data-loaded="summary.html"]').waitFor({timeout:45000});
    const allowed = (await preview.getAttribute('sandbox')).split(' ').sort();
    assert.deepEqual(allowed,['allow-downloads','allow-modals','allow-scripts']);
    const frame=page.frameLocator('#full-links iframe');
    await verifyExport(page,frame);

    // Archive links still use the parent's routing after download links are exempted.
    await frame.locator('a[href="hourly-msu.html"]').click();
    await page.locator('#full-links iframe[data-loaded="hourly-msu.html"]').waitFor();
    assert.equal(await frame.locator('h1').textContent(),'Hourly MSU vs R4HA');
    await frame.locator('a[href="summary.html"]').click();
    await page.locator('#full-links iframe[data-loaded="summary.html"]').waitFor();

    await page.goto(origin+'/Start.html#mvm-summary');
    await verifyExport(page,page.frameLocator('#mvm-summary'));

    execFileSync('python3',['examples/make_usage_period_demo.py',temp,'--mvm-audit'],{cwd:project});
    const captures=['usage-period70.rdw','usage-period89.rdw'].map(source);
    execFileSync('python3',['cost_analyzer.py',...captures,'--model',source('usage-period-model.json'),
      '--map',file('synthetic70-map.csv'),'--out',source('report.zip')],{cwd:project});
    const archiveCsv = execFileSync('unzip',['-p',source('report.zip'),'mvm-monthly.csv']);
    const [heading,...body] = archiveCsv.toString('utf8').split('\r\n').filter(Boolean);
    const jan = Buffer.from([heading,...body.filter(row=>row.startsWith('"2024-01"')),''].join('\r\n'));
    const febB = Buffer.from([heading,...body.filter(row=>row.startsWith('"2024-02"') && row.includes('"CPC-B"')),''].join('\r\n'));
    await page.goto(origin+'/SMF-Workbench.html');
    await page.locator('#files').setInputFiles(captures);
    await page.locator('#results').waitFor({state:'visible'});
    await page.locator('#advanced > summary').click();
    await page.locator('#model').setInputFiles(source('usage-period-model.json'));
    await page.locator('#full-form input[name="mapping"]').setInputFiles(file('synthetic70-map.csv'));
    await page.locator('#run-full').click();
    await page.locator('#full-links iframe[data-loaded="summary.html"]').waitFor({timeout:45000});
    await verifyBoundary(page,frame,{jan,febB});
    const [zip] = await Promise.all([page.waitForEvent('download',{timeout:10000}),
      page.locator('#full-links a[download="report.zip"]').click()]);
    assert.deepEqual(execFileSync('unzip',['-p',await zip.path(),'mvm-monthly.csv']),archiveCsv);
    await page.goto(origin+'/Start.html#mvm-usage-summary');
    await verifyBoundary(page,page.frameLocator('#mvm-usage-summary'),{jan,febB});
    console.log('Verified calendar and day-2 MVM scope audits and actual CSV bytes in the hosted and offline reports.');
  }finally{
    await browser?.close();
    server.kill();
    rmSync(temp,{recursive:true,force:true});
  }
})().catch(error=>{console.error(error);process.exitCode=1;});
