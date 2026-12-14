/* Optional actual-download check with local Playwright and Chromium. */
const assert = require('node:assert/strict');
const {execFileSync,spawn} = require('node:child_process');
const {mkdtempSync,readFileSync,rmSync} = require('node:fs');
const {tmpdir} = require('node:os');
const {join,resolve} = require('node:path');
const {chromium} = require('playwright');

const project = resolve(__dirname,'..');
const fixture = name=>resolve(project,'examples',name);
const member = (path,name)=>execFileSync('python3',['-c',
 'import sys,zipfile; sys.stdout.buffer.write(zipfile.ZipFile(sys.argv[1]).read(sys.argv[2]))',path,name]);

async function exportBytes(page,frame,name,selector='#plexCsv'){
 const exported=page.waitForEvent('download',{timeout:8000});
 await frame.locator(selector).click();
 const file=await exported;
 assert.equal(file.suggestedFilename(),name);
 return readFileSync(await file.path());
}

async function verify(page,frame){
 await frame.locator('[data-view="monthly"]').click();
 const first=frame.locator('#plexPeaks tbody tr').first();
 await first.waitFor({state:'visible'});
 assert.deepEqual(await first.locator('td').allTextContents(),['First peak','255','1','2025-02-01 22:00:00']);
 assert.match(await frame.locator('#plexHours tbody tr').nth(2).textContent(),/DEMOA1 100, DEMOA2 55.*DEMOB1 100/);
 const individual=frame.locator('#plexCpcPeaks tbody tr');
 assert.deepEqual((await individual.nth(0).locator('td').allTextContents()).slice(0,3),['CPC-A','155','2025-02-01 22:00:00']);
 assert.deepEqual((await individual.nth(1).locator('td').allTextContents()).slice(0,3),['CPC-B','130','2025-02-01 20:00:00']);
 const atPeak=frame.locator('#plexPeakContributions tbody tr');
 assert.deepEqual((await atPeak.nth(0).locator('td').allTextContents()).slice(1),['CPC-A','155','Rankable (active)','Both']);
 assert.deepEqual((await atPeak.nth(1).locator('td').allTextContents()).slice(1),['CPC-B','100','Rankable (active)','Multiplex peak']);
 const jan=await exportBytes(page,frame,'pricing-plex-mvm-family-2025-01.csv');
 assert.match(jan.toString('utf8'),/"Demo East","Demo Versions".*"Writer UTC starts agree","2025-02-01T20:00:00\+00:00".*"255","First peak"/);
 const selectedJan=jan.toString('utf8').split('\r\n');
 assert.match(selectedJan[0],/"Peak indicator","Multiplex peak coverage"/);
 assert.ok(selectedJan.some(row=>row.includes('"CPC-B","Rankable (active)","130"')&&row.includes('"CPC peak"')));
 assert.ok(selectedJan.some(row=>row.includes('"CPC-A","Rankable (active)","155"')&&row.includes('"Both"')));
 assert.ok(selectedJan.some(row=>row.includes('"CPC-B","Rankable (active)","100"')&&row.includes('"Multiplex peak"')));
 await frame.locator('#plexScope').selectOption({index:1});
 assert.deepEqual((await first.locator('td').allTextContents()).slice(0,3),['First peak','200','2']);
 assert.equal(await atPeak.count(),4);
 const product=await exportBytes(page,frame,'pricing-plex-2025-01.csv');
 assert.match(product.toString('utf8').split('\r\n')[0],/"PricingPlex","Product"/);
 await frame.locator('#plexScope').selectOption({index:0});
 await frame.locator('#monthCpcs input[value="CPC-B"]').uncheck();
 await frame.locator('#plexBody').waitFor({state:'hidden'});
 assert.equal(await frame.locator('#plexCsv').isDisabled(),true);
 await frame.locator('#usageMonth').selectOption('2025-02');
 await first.waitFor({state:'visible'});
 assert.deepEqual(await first.locator('td').allTextContents(),['First peak','155','1','2025-02-02 02:00:00']);
 assert.equal(await frame.locator('#plexHours tbody tr').nth(2).locator('td').last().textContent(),'Not a member');
 const feb=await exportBytes(page,frame,'pricing-plex-mvm-family-2025-02.csv');
 return {jan,product,feb};
}

async function verifyHistory(page,frame,expected){
 await frame.locator('[data-view="monthly"]').click();
 const exports=[];
 const [header,...lines]=expected.toString('utf8').split('\r\n');
 for(const [month,version,peak] of [['2025-01','DEMO-V2','255'],['2025-02','DEMO-DECLARED','145']]){
  await frame.locator('#usageMonth').selectOption(month);
  const roster='DEMO-REGISTERED, '+version;
  await frame.locator('#mvmFamilyConfiguration li').filter({hasText:month+': '+roster}).waitFor();
  assert.equal(await frame.locator('#mvmFamilyConfiguration li').textContent(),'Demo Versions · '+month+': '+roster);
  assert.ok((await frame.locator('#plexVersions').textContent()).includes(roster));
  assert.equal(await frame.locator('#plexPeaks tbody tr').first().locator('td').nth(1).textContent(),peak);
  const csv=await exportBytes(page,frame,'mvm-summary-'+month+'.csv','#mvmCsv');
  assert.deepEqual(csv,Buffer.from([header,...lines.filter(row=>row.startsWith('"'+month+'"')),''].join('\r\n')));
  const plex=await exportBytes(page,frame,'pricing-plex-mvm-family-'+month+'.csv');
  const records=plex.toString('utf8').trim().split('\r\n').slice(1);
  assert.ok(records.length && records.every(row=>row.includes('[""DEMO-REGISTERED"",""'+version+'""]')));
  exports.push(plex);
 }
 return exports;
}

(async()=>{
 const tmp=mkdtempSync(join(tmpdir(),'ca-plex-mvm-hosted-'));
 const server=spawn('python3',['-m','http.server','0','--bind','127.0.0.1'],{
   cwd:project,env:{...process.env,PYTHONUNBUFFERED:'1'},stdio:['ignore','pipe','ignore']});
 let browser;
 try {
  const port=await new Promise((accept,reject)=>{
   const deadline=setTimeout(()=>reject(Error('Local HTTP server did not start')),5000);
   server.on('error',reject);
   server.stdout.on('data',chunk=>{const match=String(chunk).match(/port (\d+)/);if(match){clearTimeout(deadline);accept(match[1])}});
  });
  const cpc=fixture('synthetic70-map.csv'), model=fixture('pricingplex-mvm-model.json');
  const inputs=[fixture('pricingplex-mvm-70.rdw'),fixture('pricingplex-mvm-89.rdw')];
  const result=join(tmp,'normal.zip');
  execFileSync('python3',['cost_analyzer.py',...inputs,'--model',model,'--map',cpc,'--out',result],{cwd:project});
  const origin='http://127.0.0.1:'+port;
  browser=await chromium.launch({executablePath:process.env.COST_ANALYZER_MVM_CHROMIUM,headless:true,args:['--no-proxy-server']});
  const page=await browser.newPage({acceptDownloads:true});
  async function upload(settings,check){
    await page.goto(origin+'/SMF-Workbench.html');
    await page.locator('#files').setInputFiles(inputs);
    await page.locator('#results').waitFor({state:'visible'});
    await page.locator('#advanced > summary').click();
    await page.locator('#model').setInputFiles(settings);
    await page.locator('#full-form input[name="mapping"]').setInputFiles(cpc);
    await page.locator('#run-full').click();
    await page.locator('#full-links iframe[data-loaded="summary.html"]').waitFor({timeout:45000});
    const download=page.waitForEvent('download',{timeout:8000});
    await page.locator('#full-links a[download="report.zip"]').click();
    assert.deepEqual(member(await (await download).path(),'pricing-plex-monthly.json'),member(result,'pricing-plex-monthly.json'));
    return check(page,page.frameLocator('#full-links iframe'),member(result,'mvm-monthly.csv'));
  }
  const hosted=await upload(model,verify);
  const historyModel=fixture('mvm-version-history-model.json');
  execFileSync('python3',['cost_analyzer.py',...inputs,'--model',historyModel,'--map',cpc,'--out',result],{cwd:project});
  const history=await upload(historyModel,verifyHistory);
  const standalone='https://portable.example.invalid/Start.html';
  await page.route('**/*',route=>route.request().url()===standalone
    ? route.fulfill({body:readFileSync(join(project,'Start.html')),contentType:'text/html'})
    : route.abort());
  await page.goto(standalone+'#pricing-plex-mvm-summary',{waitUntil:'domcontentloaded',timeout:90000});
  const offline=await verify(page,page.frameLocator('#pricing-plex-mvm-summary'));
  assert.deepEqual(offline,hosted);
  await page.locator('a[href="#mvm-history-summary"]').click();
  assert.deepEqual(await verifyHistory(page,page.frameLocator('#mvm-history-summary'),member(result,'mvm-monthly.csv')),history);
  console.log('Hosted JSON matches CLI; real January/February family and January product CSV downloads match the offline demo.');
 } finally {
  await browser?.close();server.kill();rmSync(tmp,{recursive:true,force:true});
 }
})().catch(error=>{console.error(error);process.exitCode=1});
