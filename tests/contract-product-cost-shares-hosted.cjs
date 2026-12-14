/* Real Workbench/Start assertions for a fixed denominator and price-gated selected CSV. */
const assert=require('node:assert/strict');
const {spawn,execFileSync}=require('node:child_process');
const {mkdtempSync,readFileSync,rmSync}=require('node:fs');
const {join,resolve}=require('node:path');
const {tmpdir}=require('node:os');
const {chromium}=require('playwright');
const project=resolve(__dirname,'..');
const ex=file=>join(project,'examples',file);
const files={contract_config:ex('demo-contract.json'),budget:ex('demo-budget.csv'),
             contract_product_costs:ex('demo-contract-product-shares.csv'),mapping:ex('committee-job-map.csv')};
const member=(archive,name)=>execFileSync('unzip',['-p',archive,name]);
const name='contract-product-cost-shares';

(async()=>{
 const root=mkdtempSync(join(tmpdir(),'ca-product-shares-'));
 const zip=join(root,'cli.zip'),raw=ex('gp-control.rdw'),model=ex('committee-model.json');
 let server,browser;
 try {
   execFileSync('python3',['cost_analyzer.py',raw,'--model',model,'--map',files.mapping,'--show-prices',
     '--contract',files.contract_config,'--budget',files.budget,'--contract-product-costs',files.contract_product_costs,
     '--contract-product-shares','--out',zip],{cwd:project});
   const expected=(month,products)=>execFileSync('python3',['-c',`
import json, sys
from zipfile import ZipFile
from contract_product_shares import csv_bytes
with ZipFile(sys.argv[1]) as z:
    report = json.loads(z.read("contract-product-cost-shares.json"))
sys.stdout.buffer.write(csv_bytes(report,through=sys.argv[2],products=json.loads(sys.argv[3])))
`,zip,month,JSON.stringify(products)],{cwd:project});
   server=spawn('python3',['-m','http.server','0','--bind','127.0.0.1'],
     {cwd:project,env:{...process.env,PYTHONUNBUFFERED:'1'}});
   const port=await new Promise((yes,no)=>{
     const timer=setTimeout(()=>no(new Error('HTTP server did not start')),8000);
     server.stdout.on('data',buf=>{const match=String(buf).match(/port ([0-9]+)/);
       if(match){clearTimeout(timer);yes(match[1]);}});
     server.on('error',no);
   });
   browser=await chromium.launch({executablePath:process.env.COST_ANALYZER_TEST_BROWSER,
     headless:true,args:['--no-proxy-server']});
   const page=await browser.newPage({acceptDownloads:true});
   const url=file=>'http://127.0.0.1:'+port+'/'+file;
   const input=name=>page.locator('#full-form input[name="'+name+'"]');
   const download=async element=>(await Promise.all([page.waitForEvent('download'),element.click()]))[0];
   const errors=[];
   page.on('pageerror',e=>errors.push(e.message));
   async function inspect(frame){
     const picker=frame.locator('#product-shares-month');
     const controls=frame.locator('#product-shares-controls tr');
     const rows=frame.locator('#product-shares-products tr');
     const all=['DEMO-CREDIT','DEMO-DB','DEMO-OS','DEMO-ZERO'];
     const probe=(row)=>rows.filter({hasText:row});
     const readControls=()=>controls.locator('td:nth-child(2)').allTextContents();
     const save=async(month,products)=>{
       const file=await download(frame.getByRole('button',{name:'Export selected shares CSV'}));
       assert.equal(file.suggestedFilename(),name+'-'+month+'.csv');
       assert.deepEqual(readFileSync(await file.path()),expected(month,products));
     };
     await frame.getByRole('heading',{name:'Product Summary: shares of contract cost'}).waitFor();
     assert.equal(await picker.inputValue(),'2025-03');
     assert.deepEqual(await readControls(),['225','945']);
     assert.deepEqual(await controls.locator('td:nth-child(8)').allTextContents(),['9','108']);
     let db=await probe('DEMO-DB').locator('td').allTextContents();
     assert.deepEqual([db[1],db[2],db[4],db[5]],['205','≈ 91.1111%','756','80%']);
     assert.match(db[3],/820\/9%/);
     assert.match(db[6],/Known actual 205.*Known supplied projection 551/);
     assert.match(await probe('DEMO-CREDIT').innerText(),/-4%.*-0\.9524%/s);
     assert.match(await probe('DEMO-ZERO').innerText(),/0%.*0%/s);
     assert.match(await probe('DEMO-OS').innerText(),/90 \(known only\).*not itemized \(2025-06\).*unknown amount \(2025-05\)/s);
     await save('2025-03',all);
     await frame.getByRole('button',{name:'Clear products'}).click();
     assert.equal(await rows.count(),0);
     assert.deepEqual(await readControls(),['225','945']);
     await save('2025-03',[]);
     await frame.getByRole('checkbox',{name:'DEMO-DB'}).check();
     assert.equal(await rows.count(),1);
     assert.deepEqual(await readControls(),['225','945']);
     await save('2025-03',['DEMO-DB']);
     await picker.selectOption('2025-04');
     assert.deepEqual(await readControls(),['—','945']);
     assert.deepEqual(await controls.locator('td:nth-child(3)').allTextContents(),['225','945']);
     db=await probe('DEMO-DB').locator('td').allTextContents();
     assert.deepEqual([db[1],db[2],db[4],db[5]],['205 (known only)','—','756','80%']);
     await save('2025-04',['DEMO-DB']);
   }
   await page.goto(url('SMF-Workbench.html'));
   await page.locator('#files').setInputFiles(raw);
   await page.locator('#results').waitFor({state:'visible'});
   await page.locator('#advanced > summary').click();
   await page.locator('#model').setInputFiles(model);
   for(const [key,file] of Object.entries(files))await input(key).setInputFiles(file);
   await input('contract_product_shares').check();
   await page.locator('#run-full').click();
   await page.waitForFunction(()=>document.querySelector('#full-status').textContent.includes('enable --show-prices'));
   assert.equal(await page.locator('#full-links').isHidden(),true);
   await input('show_prices').check();
   await page.locator('#run-full').click();
   await page.locator('#full-links iframe[data-loaded="summary.html"]').waitFor({timeout:65000});
   const frame=page.frameLocator('#full-links iframe');
   await frame.getByRole('link',{name:/Contract and consumption/}).click();
   await page.locator('#full-links iframe[data-loaded="contract.html"]').waitFor();
   await frame.getByRole('link',{name:'Product Summary: cost shares',exact:true}).click();
   assert.equal(await frame.locator(':focus').getAttribute('id'),'product-cost-shares');
   await inspect(frame);
   const archive=await download(page.locator('#full-links a[download="report.zip"]'));
   for(const file of [name+'.csv',name+'.json','contract-product-costs.csv','contract-product-cost-to-date.csv','contract-variance.csv'])
     assert.deepEqual(member(await archive.path(),file),member(zip,file));
   await page.goto(url('Start.html#product-cost-shares'),{waitUntil:'domcontentloaded'});
   await page.context().setOffline(true);
   await inspect(page.frameLocator('#product-cost-shares'));
   assert.deepEqual(errors,[]);
   console.log('Hosted price gate, exact shares, fixed filtered controls and offline CSV all passed.');
 }finally{
   await browser?.close();
   server?.kill();
   rmSync(root,{recursive:true,force:true});
 }
})().catch(error=>{console.error(error);process.exitCode=1;});
