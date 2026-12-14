/* Actual Workbench price gate, forecast/source drilldown, and portable bound downloads. */
const assert=require('node:assert/strict');
const {spawn,execFileSync}=require('node:child_process');
const {mkdtempSync,readFileSync,rmSync}=require('node:fs');
const {join,resolve}=require('node:path');
const {tmpdir}=require('node:os');
const {chromium}=require('playwright');
const project=resolve(__dirname,'..');
const ex=name=>join(project,'examples',name);
const member=(archive,name)=>execFileSync('unzip',['-p',archive,name],{maxBuffer:16*1024*1024});
const prefix='contract-cost-table-forecast';
const downloads=['contract-cost-table-replay.json',prefix+'.csv'];

(async()=>{
 const root=mkdtempSync(join(tmpdir(),'ca-forecast-hosted-'));
 const raw=join(root,'base-tier-monthly.rdw'), model=join(root,'base-tier-monthly-model.json'),
       activity=join(root,'base-tier-activity.csv'), mapping=ex('synthetic70-map.csv'),
       contract=ex('demo-contract-cost-table-forecast.json'), budget=ex('demo-contract-cost-table-budget.csv'),
       zip=join(root,'cli.zip');
 let browser,server;
 try{
   execFileSync('python3',['examples/make_base_tier_pricing_demo.py',root],{cwd:project});
   execFileSync('python3',['cost_analyzer.py',raw,'--model',model,'--map',mapping,'--activity',activity,
     '--contract',contract,'--budget',budget,'--show-prices','--out',zip],{cwd:project});
   server=spawn('python3',['-m','http.server','0','--bind','127.0.0.1'],{cwd:project,env:{...process.env,PYTHONUNBUFFERED:'1'}});
   const port=await new Promise((resolve,reject)=>{
     const timer=setTimeout(()=>reject(new Error('HTTP server did not start')),8000);
     server.stdout.on('data',buf=>{
       const match=String(buf).match(/port ([0-9]+)/);
       if(match){clearTimeout(timer);resolve(match[1]);}
     });
     server.on('error',reject);
   });
   browser=await chromium.launch({executablePath:process.env.COST_ANALYZER_TEST_BROWSER,
     headless:true,args:['--no-proxy-server']});
   const page=await browser.newPage({acceptDownloads:true});
   const url=name=>'http://127.0.0.1:'+port+'/'+name;
   const file=(name,path)=>page.locator('#full-form input[name="'+name+'"]').setInputFiles(path);
   await page.goto(url('SMF-Workbench.html'));
   await page.locator('#files').setInputFiles(raw);
   await page.locator('#results').waitFor({state:'visible'});
   await page.locator('#advanced > summary').click();
   await page.locator('#model').setInputFiles(model);
   await file('mapping',mapping);
   await file('activity',activity);
   await file('contract_config',contract);
   await file('budget',budget);
   await page.locator('#run-full').click();
   await page.waitForFunction(()=>document.querySelector('#full-status').textContent.includes('enable --show-prices'));
   assert.equal(await page.locator('#full-links').isHidden(),true);
   await page.locator('#full-form input[name="show_prices"]').check();
   const frame=page.frameLocator('#full-links iframe');
   const download=async element=>(await Promise.all([page.waitForEvent('download'),element.click()]))[0];
   async function openReport(){
     await page.locator('#run-full').click();
     await page.locator('#full-links iframe[data-loaded="summary.html"]').waitFor({timeout:65000});
     await frame.getByRole('link',{name:/Contract and consumption/}).click();
     await page.locator('#full-links iframe[data-loaded="contract.html"]').waitFor();
   }
   async function inspect(frame){
     await frame.getByRole('link',{name:'Cost-table forecast scenario',exact:true}).click();
     assert.equal(await frame.locator(':focus').getAttribute('id'),'contract-cost-table-forecast');
     const month=frame.locator('[data-forecast-billing="2024-05"]');
     assert.deepEqual((await month.locator('td').allTextContents()).slice(0,8),
       ['2024-02','Site renewal · event 2024-05','100','—','80','139.25','139.25','Modeled projection']);
     assert.deepEqual((await frame.locator('#billing-2024-05 td').allTextContents()).slice(0,3),['100','—','80']);
     const delay=frame.locator('#forecast-delay');
     const preview=month=>frame.locator('[data-delay-month="'+month+'"] td').allTextContents();
     await delay.selectOption('2024-05/2024-06');
     assert.deepEqual(await preview('2024-04'),['—','—','120','Site scenario','120','Modeled projection']);
     assert.deepEqual(await preview('2024-05'),['—','80','139.25','Site scenario','123','Modeled projection']);
     assert.deepEqual(await preview('2024-06'),['0','—','—','Site renewal','—','Submitted actual protected']);
     assert.deepEqual(await preview('2024-08'),['—','—','—','Site renewal','—','No explicit usage-month mapping']);
     assert.equal((await month.locator('td').allTextContents())[5],'139.25');
     await delay.selectOption('');
     assert.deepEqual(await preview('2024-05'),['—','80','139.25','Site renewal','139.25','Modeled projection']);
     await delay.selectOption('2024-05/2024-06');
     const scope=frame.locator('details[data-forecast-scope="2024-05"]');
     await scope.locator('summary').click();
     await scope.getByRole('cell',{name:'139.25',exact:true}).waitFor();
     const paths={};
     for(const name of downloads){
       const out=await download(frame.locator('#contract-cost-table-forecast a[download="'+name+'"]'));
       assert.equal(out.suggestedFilename(),name);
       paths[name]=await out.path();
       assert.deepEqual(readFileSync(paths[name]),member(zip,name));
     }
     return paths['contract-cost-table-replay.json'];
   }
   await openReport();
   const replay=await inspect(frame);
   const archive=await download(page.locator('#full-links a[download="report.zip"]'));
   for(const name of [...downloads,prefix+'.json','contract.json','contract-variance.csv'])
     assert.deepEqual(member(await archive.path(),name),member(zip,name));
   await file('contract_config',replay);
   await openReport();
   const replayArchive=await download(page.locator('#full-links a[download="report.zip"]'));
   assert.deepEqual(member(await replayArchive.path(),prefix+'.json'),member(zip,prefix+'.json'));
   const gap=join(root,'gap');
   execFileSync('python3',['examples/make_base_tier_pricing_demo.py',gap,'--gap'],{cwd:project});
   await page.locator('#files').setInputFiles(join(gap,'base-tier-monthly.rdw'));
   await page.locator('#results').waitFor({state:'visible'});
   await file('contract_config',contract);
   await openReport();
   await frame.locator('#forecast-delay').selectOption('2024-05/2024-06');
   assert.deepEqual(await frame.locator('[data-delay-month="2024-05"] td').allTextContents(),
     ['—','80','—','Site scenario','—','Incomplete or ineligible pricing basis']);
   await page.goto(url('Start.html#contract-forecast-contract'));
   await inspect(page.frameLocator('#contract-forecast-contract'));
   await page.goto(url('Start.html#one-contract'));
   const legacy=page.frameLocator('#one-contract');
   await legacy.getByRole('heading',{name:'Contract and consumption',exact:true}).waitFor();
   assert.equal(await legacy.locator('#contract-cost-table-forecast').count(),0);
   await legacy.locator('#to-date-button').click();
   assert.equal(await legacy.locator('#to-date-chart').isVisible(),true);
   console.log('Hosted price gate, immutable submitted figures, exact forecast downloads, replay and inherited Start passed.');
 }finally{
   await browser?.close();
   server?.kill();
   rmSync(root,{recursive:true,force:true});
 }
})().catch(error=>{console.error(error);process.exitCode=1;});
