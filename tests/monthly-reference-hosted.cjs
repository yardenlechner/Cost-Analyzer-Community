/* Optional hosted Pyodide and packaged demo acceptance using Playwright and Chromium. */
const assert=require('node:assert/strict');
const {chromium}=require('playwright');
const {spawn,execFileSync}=require('node:child_process');
const fs=require('node:fs');
const os=require('node:os');
const {resolve}=require('node:path');
process.chdir(resolve(__dirname,'..'));
(async()=>{
 const root=fs.mkdtempSync(resolve(os.tmpdir(),'ca-reference-browser-'));
 let browser, server;
 try {
  execFileSync('python',['examples/make_monthly_reference_demo.py',root],{env:{...process.env,PYTHONDONTWRITEBYTECODE:'1'}});
  const reference=JSON.parse(fs.readFileSync('examples/published-reference-zos.json','utf8'));
  reference.hours[4].msu='111.125';
  const referencePath=resolve(root,'reference.json');
  fs.writeFileSync(referencePath,JSON.stringify(reference));
  server=spawn('python',['-m','http.server','0','--bind','127.0.0.1'],{env:{...process.env,PYTHONUNBUFFERED:'1'}});
  const port=await new Promise((resolve,reject)=>{
    const timeout=setTimeout(()=>reject(new Error('HTTP server did not start')),5000);
    server.stdout.on('data', buf=>{const match=String(buf).match(/port ([0-9]+)/);if(match){clearTimeout(timeout);resolve(match[1]);}});
    server.on('error',reject);
  });
  browser=await chromium.launch({executablePath:process.env.COST_ANALYZER_REFERENCE_CHROMIUM,headless:true,args:['--no-sandbox','--no-proxy-server']});
  const page=await browser.newPage({acceptDownloads:true});
  page.on('pageerror',err=>console.error(err.message));
  const origin='http://127.0.0.1:'+port;
  await page.goto(origin+'/SMF-Workbench.html');
  await page.locator('#files').setInputFiles(resolve(root,'published-hourly-synthetic70.rdw'));
  await page.locator('#results').waitFor({state:'visible'});
  await page.locator('#advanced > summary').click();
  await page.locator('#model').setInputFiles(resolve(root,'published-hourly-model.json'));
  await page.locator('#full-form input[name="mapping"]').setInputFiles(resolve(root,'published-hourly-map.csv'));
  await page.locator('#full-form input[name="activity"]').setInputFiles(resolve('examples/presence.csv'));
  await page.locator('#full-form input[name="monthly_reference"]').setInputFiles(referencePath);
  await page.locator('#run-full').click();
  await page.locator('#full-links iframe[data-loaded="summary.html"]').waitFor({timeout:45000});
  const frame=page.frameLocator('#full-links iframe');
  await frame.locator('[data-view="monthly"]').click();
  await frame.locator('a[href="monthly-reference.html"]').click();
  await page.locator('#full-links iframe[data-loaded="monthly-reference.html"]').waitFor();
  assert.match(await frame.locator('.callout').textContent(),/Sample has differences/);
  assert.deepEqual(await frame.locator('tr.finding td').allTextContents(),
    ['2025-01-01 04:00:00','Measured','110','A, B','Measured','111.125','A, B','-1.125','Different MSU']);
  const zipped=page.waitForEvent('download');
  await page.locator('#full-links a[download="report.zip"]').click();
  const archive=await zipped;
  const replay=JSON.parse(execFileSync('unzip',['-p',await archive.path(),'monthly-reference.json'],{encoding:'utf8'}));
  assert.equal(replay.assessment,'sample_differences');
  assert.equal(replay.counts.month_expected,744);
  assert.equal(replay.counts.outside_comparison_range,739);
  assert.equal(replay.peaks[1].reference[0],'111.125');
  await frame.locator('a[href="summary.html"]').click();
  await page.locator('#full-links iframe[data-loaded="summary.html"]').waitFor();
  await page.goto(origin+'/Start.html#reference-monthly-reference');
  assert.match(await page.frameLocator('#reference-monthly-reference').locator('.callout').textContent(), /Sample matches/);
  console.log('Hosted binary upload, reference JSON, ZIP evidence, page routing and portable IBM sample all passed.');
 }finally{await browser?.close();server?.kill();fs.rmSync(root,{recursive:true,force:true});}
})().catch(err=>{console.error(err);process.exitCode=1;});
