/* Optional end-to-end budget event and replay downloads with Playwright and Chromium. */
const assert=require('node:assert/strict');
const {chromium}=require('playwright');
const {spawn,execFileSync}=require('node:child_process');
const fs=require('node:fs');
const os=require('node:os');
const {join,resolve}=require('node:path');
const project=resolve(__dirname,'..');
const example=name=>join(project,'examples',name);
const zipped=(path,name)=>execFileSync('python3',['-c',
 'import sys,zipfile; sys.stdout.buffer.write(zipfile.ZipFile(sys.argv[1]).read(sys.argv[2]))',path,name]);

(async()=>{
 const tmp=fs.mkdtempSync(join(os.tmpdir(),'ca-budget-events-'));
 const server=spawn('python3',['-m','http.server','0','--bind','127.0.0.1'],{
   cwd:project,env:{...process.env,PYTHONUNBUFFERED:'1'},stdio:['ignore','pipe','ignore']});
 let browser;
 try {
  const port=await new Promise((accept,reject)=>{
   const deadline=setTimeout(()=>reject(Error('Local HTTP server did not start')),5000);
   server.on('error',reject);
   server.stdout.on('data',chunk=>{const match=String(chunk).match(/port (\d+)/);if(match){clearTimeout(deadline);accept(match[1])}});
  });
  const input=example('gp-control.rdw'), model=example('committee-model.json'), map=example('committee-job-map.csv');
  const config=example('demo-contract-budget-events.json'), budget=example('demo-budget.csv');
  const normal=join(tmp,'normal.zip');
  execFileSync('python3',['cost_analyzer.py',input,'--model',model,'--map',map,'--contract',config,'--budget',budget,
    '--show-prices','--out',normal],{cwd:project});
  browser=await chromium.launch({executablePath:process.env.COST_ANALYZER_CONTRACT_CHROMIUM,headless:true,args:['--no-proxy-server']});
  const page=await browser.newPage({acceptDownloads:true});
  const origin='http://127.0.0.1:'+port;
  await page.goto(origin+'/SMF-Workbench.html');
  await page.locator('#files').setInputFiles(input);
  await page.locator('#results').waitFor({state:'visible'});
  await page.locator('#advanced > summary').click();
  await page.locator('#model').setInputFiles(model);
  for(const [field,value] of Object.entries({mapping:map,contract_config:config,budget})){
    await page.locator(`#full-form input[name="${field}"]`).setInputFiles(value);
  }
  await page.locator('#run-full').click();
  await page.waitForFunction(()=>document.querySelector('#full-status').textContent.includes('enable --show-prices'));
  assert.equal(await page.locator('#full-links').isHidden(),true);
  await page.locator('#full-form input[name="show_prices"]').check();
  await page.locator('#run-full').click();
  await page.locator('#full-links iframe[data-loaded="summary.html"]').waitFor({timeout:45000});
  const full=page.frameLocator('#full-links iframe');
  await full.locator('a[href="contract.html"]').click();
  await page.locator('#full-links iframe[data-loaded="contract.html"]').waitFor();

  async function download(anchor){
   const waiting=page.waitForEvent('download',{timeout:8000});
   await anchor.click();return await waiting;
  }
  async function verify(view){
   const events=view.locator('#budget-events + p + div tbody tr');
   assert.equal(await events.count(),2);
   const comparison=view.locator('#budget-comparison tbody tr');
   assert.equal(await comparison.count(),12);
   assert.deepEqual(await comparison.nth(3).locator('td').allTextContents(),
                    ['Projected','80','+5','-2.50','Includes projections','305','+5','-2.50']);
   assert.deepEqual(await comparison.last().locator('td').allTextContents(),
                    ['Projected','80','+5','+9.75','Includes projections','945','+45','+51.00']);
   await comparison.last().locator('a').click();
   assert.equal(await view.locator('tr:focus').getAttribute('id'),'billing-2025-12');
   await view.locator('#to-date-button').click();
   await events.first().locator('a[href="#billing-2025-04"]').click();
   assert.equal(await view.locator('tr:focus').getAttribute('id'),'billing-2025-04');
   assert.deepEqual((await view.locator('tr:focus td').allTextContents()).slice(0,8),
                    ['82.50','—','80','Projected','-2.50','307.50','305','-2.50']);
   for(const name of ['contract-variance.csv','contract-replay.json']){
    const downloaded=await download(view.locator(`a[download="${name}"]`));
    assert.equal(downloaded.suggestedFilename(),name);
    assert.deepEqual(fs.readFileSync(await downloaded.path()),zipped(normal,name));
    if(name==='contract-replay.json'){
     const result=execFileSync('python3',[join(project,'contract.py'),await downloaded.path(),budget]);
     assert.deepEqual(JSON.parse(result),JSON.parse(zipped(normal,'contract.json')));
    }
   }
  }
  await verify(full);
  const archive=await download(page.locator('#full-links a[download="report.zip"]'));
  for(const member of ['contract.json','contract-variance.csv','contract-replay.json']){
   assert.deepEqual(zipped(await archive.path(),member),zipped(normal,member));
  }
  const gap=join(tmp,'gap.csv');
  fs.writeFileSync(gap,fs.readFileSync(budget,'utf8').replace('2025-06,75,,80,','2025-06,75,,,'));
  await page.locator('#full-form input[name="budget"]').setInputFiles(gap);
  await page.locator('#run-full').click();
  await page.locator('#full-links iframe[data-loaded="summary.html"]').waitFor({timeout:45000});
  await full.locator('a[href="contract.html"]').click();
  const rows=full.locator('#budget-comparison tbody tr');
  await rows.last().waitFor();
  assert.deepEqual(await rows.nth(5).locator('td').allTextContents(),['Unknown','—','—','—','Unknown','—','—','—']);
  for(let i=6;i<12;i++) assert.deepEqual(await rows.nth(i).locator('td').allTextContents(),
                    ['Projected','80','+5','+9.75','Unknown','—','—','—']);
  await page.goto(origin+'/Start.html#contract-events-contract');
  await verify(page.frameLocator('#contract-events-contract'));
  console.log('Hidden prices gate, hosted/CLI archive JSON, and real hosted/portable CSV and replay downloads passed.');
 }finally{
  await browser?.close();server.kill();fs.rmSync(tmp,{recursive:true,force:true});
 }
})().catch(error=>{console.error(error);process.exitCode=1});
