/* Real Workbench price gate, contract drilldown, and actual downloaded archive and CSV. */
const assert=require('node:assert/strict');
const {spawn,execFileSync}=require('node:child_process');
const {mkdtempSync,readFileSync,rmSync}=require('node:fs');
const {join,resolve}=require('node:path');
const {tmpdir}=require('node:os');
const {chromium}=require('playwright');

const project=resolve(__dirname,'..');
const example=name=>join(project,'examples',name);
const member=(archive,name)=>execFileSync('unzip',['-p',archive,name]);

(async()=>{
 const root=mkdtempSync(join(tmpdir(),'ca-product-hosted-'));
 const zip=join(root,'cli.zip');
 const raw=example('gp-control.rdw'), model=example('committee-model.json'),
       mapping=example('committee-job-map.csv'), contract=example('demo-contract.json'),
       budget=example('demo-budget.csv'), detail=example('demo-contract-product-costs.csv');
 let browser,server;
 try{
   execFileSync('python3',['cost_analyzer.py',raw,'--model',model,'--map',mapping,
     '--contract',contract,'--budget',budget,'--contract-product-costs',detail,'--show-prices','--out',zip],{cwd:project});
   server=spawn('python3',['-m','http.server','0','--bind','127.0.0.1'],
                {cwd:project,env:{...process.env,PYTHONUNBUFFERED:'1'}});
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
   await page.goto(url('SMF-Workbench.html'));
   await page.locator('#files').setInputFiles(raw);
   await page.locator('#results').waitFor({state:'visible'});
   await page.locator('#advanced > summary').click();
   await page.locator('#model').setInputFiles(model);
   for(const [name,path] of Object.entries({mapping,contract_config:contract,budget,contract_product_costs:detail}))
     await page.locator('#full-form input[name="'+name+'"]').setInputFiles(path);
   await page.locator('#run-full').click();
   await page.waitForFunction(()=>document.querySelector('#full-status').textContent.includes('enable --show-prices'));
   assert.equal(await page.locator('#full-links').isHidden(),true);
   await page.locator('#full-form input[name="show_prices"]').check();
   await page.locator('#run-full').click();
   await page.locator('#full-links iframe[data-loaded="summary.html"]').waitFor({timeout:65000});
   const frame=page.frameLocator('#full-links iframe');
   await frame.getByRole('link',{name:/Contract and consumption/}).click();
   await page.locator('#full-links iframe[data-loaded="contract.html"]').waitFor();
   const download=async element=>(await Promise.all([page.waitForEvent('download'),element.click()]))[0];
   async function panel(frame) {
     await frame.getByRole('link',{name:'Software cost by product',exact:true}).click();
     assert.equal(await frame.locator(':focus').getAttribute('id'),'software-product-costs');
     assert.equal(await frame.locator('#control-summary').textContent(),
       'Control 75 → 75 (0) · Comparable products (2 of 2) 0 · Unexplained 0');
     const changes=frame.locator('#control-comparison tbody td');
     assert.deepEqual(await changes.allTextContents(),['DEMO-DB','75','80','+5','DEMO-OS','0','-5','-5']);
     await frame.locator('#control-from').selectOption('2025-01');
     assert.deepEqual(await changes.allTextContents(),['DEMO-DB','50','80','+30','DEMO-OS','25','-5','-30']);
     const controls=frame.locator('#product-cost-controls');
     const unchanged=await controls.textContent();
     await frame.locator('#product-cost-month').selectOption('2025-04');
     await frame.locator('#product-cost-product').selectOption({label:'DEMO-OS'});
     const visible=frame.locator('#product-cost-details tr[data-month]:visible');
     assert.deepEqual(await visible.locator('td').allTextContents(),['DEMO-OS','—','—','Not itemized']);
     assert.equal(await controls.textContent(),unchanged);
     const apr=controls.locator('tr[data-month="2025-04"]');
     assert.deepEqual((await apr.locator('td').allTextContents()).slice(0,6),
       ['Projected','80','Projected','60','20','Partially itemized']);
     const csv=await download(frame.locator('#product-cost-download'));
     assert.equal(csv.suggestedFilename(),'contract-product-costs.csv');
     return readFileSync(await csv.path());
   }
   async function toDate(frame) {
     await frame.getByRole('link',{name:'Products: Cost to Date',exact:true}).click();
     assert.equal(await frame.locator(':focus').getAttribute('id'),'software-product-cost-to-date');
     const selected=frame.locator('#product-to-date-month'), scope=frame.locator('#product-to-date-scope');
     const control=frame.locator('#product-to-date-controls tbody tr:visible');
     const values=frame.locator('#product-to-date-details tbody tr:visible');
     const amounts=async row=>(await row.locator('td').allTextContents()).slice(0,3);
     assert.equal(await selected.inputValue(),'2025-03');
     await scope.selectOption('actual');
     assert.deepEqual(await amounts(control),['225','225','Complete']);
     assert.deepEqual(await amounts(values.filter({hasText:'DEMO-DB'})),['205','205','Complete']);
     assert.deepEqual(await amounts(values.filter({hasText:'DEMO-OS'})),['20','20','Complete']);
     await selected.selectOption('2025-04');
     await scope.selectOption('combined');
     const whole=await control.textContent();
     assert.deepEqual(await amounts(control),['305','305','Complete']);
     assert.deepEqual(await amounts(values.filter({hasText:'DEMO-DB'})),['265','265','Complete']);
     assert.deepEqual(await amounts(values.filter({hasText:'DEMO-OS'})),['20','—','Partial']);
     await frame.locator('#product-to-date-product').selectOption({label:'DEMO-OS'});
     assert.equal(await values.count(),1);
     assert.equal(await control.textContent(),whole);
     await scope.selectOption('projected');
     assert.deepEqual(await amounts(values),['—','—','Unavailable']);
     const csv=await download(frame.locator('#product-to-date-download'));
     assert.equal(csv.suggestedFilename(),'contract-product-cost-to-date.csv');
     return readFileSync(await csv.path());
   }
   const full=await panel(frame);
   const fullToDate=await toDate(frame);
   assert.deepEqual(fullToDate,member(zip,'contract-product-cost-to-date.csv'));
   assert.deepEqual(full,member(zip,'contract-product-costs.csv'));
   const archive=await download(page.locator('#full-links a[download="report.zip"]'));
   for(const name of ['contract-product-costs.csv','contract-product-costs.json','contract-product-cost-to-date.csv',
     'contract-product-cost-to-date.json','contract-variance.csv','contract.json'])
     assert.deepEqual(member(await archive.path(),name),member(zip,name));
   const standalone='https://portable.example.invalid/Start.html';
   await page.route('**/*',route=>route.request().url()===standalone
     ? route.fulfill({body:readFileSync(join(project,'Start.html')),contentType:'text/html'})
     : route.abort());
   await page.goto(standalone+'#contract-products-contract');
   const portable=await panel(page.frameLocator('#contract-products-contract'));
   assert.deepEqual(portable,full);
   assert.deepEqual(await toDate(page.frameLocator('#contract-products-contract')),fullToDate);
   console.log('Hosted price gate, monthly and cost-to-date controls, exact downloads, and offline contract product view passed.');
 }finally{
   await browser?.close();
   server?.kill();
   rmSync(root,{recursive:true,force:true});
 }
})().catch(error=>{console.error(error);process.exitCode=1;});
