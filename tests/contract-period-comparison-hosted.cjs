/* Price-gated full browser uploads, real comparisons and portable exact files. */
const assert=require('node:assert/strict');
const {execFileSync,spawn}=require('node:child_process');
const {mkdtempSync,readFileSync,rmSync}=require('node:fs');
const {join,resolve}=require('node:path');
const {tmpdir}=require('node:os');
const {chromium}=require('playwright');

const project=resolve(__dirname,'..'), ex=name=>join(project,'examples',name);
const name='contract-period-comparison', member=(zip,key)=>execFileSync('unzip',['-p',zip,key]);

(async()=>{
 const root=mkdtempSync(join(tmpdir(),'ca-period-comparison-hosted-')), archive=join(root,'cli.zip');
 const raw=ex('gp-control.rdw'), model=ex('committee-model.json'), map=ex('committee-job-map.csv'),
       contract=ex('demo-contract-budget-events.json'), budget=ex('demo-budget.csv'),
       plan=ex('demo-contract-comparison.json'), second=ex('demo-contract-comparison-budget.csv');
 let browser,server;
 try{
   execFileSync('python3',['cost_analyzer.py',raw,'--model',model,'--map',map,'--contract',contract,'--budget',budget,
                '--contract-period-comparison',plan,'--contract-comparison-budget',second,'--show-prices','--out',archive],{cwd:project});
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
   browser=await chromium.launch({executablePath:process.env.COST_ANALYZER_TEST_BROWSER,headless:true,
                                  args:['--no-proxy-server']});
   const page=await browser.newPage({acceptDownloads:true});
   const url=path=>'http://127.0.0.1:'+port+'/'+path;
   await page.goto(url('SMF-Workbench.html'));
   await page.locator('#files').setInputFiles(raw);
   await page.locator('#results').waitFor({state:'visible'});
   await page.locator('#advanced > summary').click();
   await page.locator('#model').setInputFiles(model);
   for(const [key,path] of Object.entries({mapping:map,contract_config:contract,budget,
                                           contract_period_comparison:plan,contract_comparison_budget:second}))
     await page.locator('#full-form input[name="'+key+'"]').setInputFiles(path);
   await page.locator('#run-full').click();
   await page.waitForFunction(()=>document.querySelector('#full-status').textContent.includes('enable --show-prices'));
   assert.equal(await page.locator('#full-links').isHidden(),true);
   await page.locator('#full-form input[name="show_prices"]').check();
   await page.locator('#run-full').click();
   await page.locator('#full-links iframe[data-loaded="summary.html"]').waitFor({timeout:65000});
   const full=page.frameLocator('#full-links iframe');
   await full.getByRole('link',{name:/Contract and consumption/}).click();
   await page.locator('#full-links iframe[data-loaded="contract.html"]').waitFor();
   await full.getByRole('link',{name:'Contract period comparison',exact:true}).click();
   await page.locator('#full-links iframe[data-loaded="contract-period-comparison.html"]').waitFor();
   const download=async element=>(await Promise.all([page.waitForEvent('download'),element.click()]))[0];
   async function check(frame) {
     await frame.getByRole('heading',{name:'Contract period comparison',exact:true}).waitFor();
     const rows=frame.locator('#comparison-monthly tbody tr');
     const fields=async i=>rows.nth(i).locator('td').allTextContents();
     assert.deepEqual((await fields(0)).slice(0,12),
       ['2025-01','75','75','0','Actual','—','2026-07','80','90','10','Actual','—']);
     assert.deepEqual((await fields(1)).slice(6,11),['2026-08','80','0','-80','Actual']);
     assert.deepEqual((await fields(2)).slice(6,11),['2026-09','80','—','—','Unavailable']);
     assert.deepEqual((await fields(3)).slice(6,12),['2026-10','85','79','-6','Supplied projection','2026-10 · October budget revision']);
     assert.deepEqual((await fields(4)).slice(6,11),['2026-11','85','-5','-90','Actual']);
     await frame.getByRole('button',{name:'Monthly variance'}).click();
     assert.equal(await frame.locator('#comparison-chart-charge').isHidden(),true);
     assert.equal(await frame.locator('#comparison-chart-variance').isVisible(),true);
     assert.equal(await frame.locator('#comparison-chart-variance .grouped li').count(),12);
     await frame.getByRole('button',{name:'Stacked',exact:true}).click();
     await frame.getByRole('button',{name:'Monthly charge',exact:true}).click();
     const charge=frame.locator('#comparison-stacked-charge');
     assert.equal(await charge.isVisible(),true);
     assert.equal(await frame.locator('#comparison-chart-charge').isHidden(),true);
     const reference=charge.locator('[data-stack-side="reference"]'), comparison=charge.locator('[data-stack-side="comparison"]');
     assert.equal(await reference.getAttribute('data-scale-max'),'100');
     assert.equal(await comparison.getAttribute('data-scale-max'),'100');
     const referencePoints=reference.locator('button[data-stack-point]'), comparisonPoints=comparison.locator('button[data-stack-point]');
     assert.equal(await referencePoints.count(),12);
     assert.equal(await comparisonPoints.count(),12);
     assert.equal(await referencePoints.first().getAttribute('data-month'),'2025-01');
     assert.equal(await comparisonPoints.first().getAttribute('data-month'),'2026-07');
     await comparisonPoints.first().focus();
     await page.keyboard.press('ArrowRight');
     assert.equal(await frame.locator(':focus').getAttribute('data-month'),'2026-08');
     const comparedDetail=charge.locator('#stack-charge-comparison-detail');
     assert.equal(await comparedDetail.locator('[data-detail="charge"]').textContent(),'0');
     assert.equal(await comparisonPoints.nth(1).locator('[data-mark]').getAttribute('data-mark'),'zero');
     await page.keyboard.press('ArrowRight');
     assert.equal(await comparedDetail.locator('[data-detail="charge"]').textContent(),'—');
     assert.equal(await comparisonPoints.nth(2).locator('[data-mark]').getAttribute('data-mark'),'missing');
     await frame.getByRole('button',{name:'Monthly variance',exact:true}).click();
     const variance=frame.locator('#comparison-stacked-variance');
     assert.equal(await variance.locator('#stack-variance-comparison-detail [data-detail="month"]').textContent(),'2026-09');
     const oct=variance.locator('[data-stack-point="comparison"][data-month="2026-10"]');
     await oct.focus();
     await page.keyboard.press('Enter');
     const details=variance.locator('#stack-variance-comparison-detail');
     assert.equal(await details.locator('[data-detail="charge"]').textContent(),'79');
     assert.equal(await details.locator('[data-detail="budget"]').textContent(),'85');
     assert.equal(await details.locator('[data-detail="variance"]').textContent(),'-6');
     assert.equal(await details.locator('[data-detail="source"]').textContent(),'Supplied projection');
     assert.equal(await oct.locator('[data-mark]').getAttribute('data-mark'),'negative');
     assert.match(await oct.locator('[data-mark]').getAttribute('style'),/^top:50%/);
     const november=variance.locator('[data-stack-point="comparison"][data-month="2026-11"]');
     await november.click();
     assert.equal(await details.locator('[data-detail="charge"]').textContent(),'-5');
     await frame.getByRole('button',{name:'Grouped',exact:true}).click();
     assert.equal(await frame.locator('#comparison-chart-variance').isVisible(),true);
     for(const suffix of ['csv','json']) {
       const filename=name+'.'+suffix, dl=await download(frame.locator(`a[download="${filename}"]`));
       assert.equal(dl.suggestedFilename(),filename);
       assert.deepEqual(readFileSync(await dl.path()),member(archive,filename));
     }
   }
   await check(full);
   const zip=await download(page.locator('#full-links a[download="report.zip"]'));
   for(const suffix of ['csv','json'])
     assert.deepEqual(member(await zip.path(),name+'.'+suffix),member(archive,name+'.'+suffix));
   const standalone='https://portable.example.invalid/Start.html';
   await page.route('**/*',route=>route.request().url()===standalone
     ? route.fulfill({body:readFileSync(join(project,'Start.html')),contentType:'text/html'})
     : route.abort());
   await page.goto(standalone+'#contract-events-contract-period-comparison',{waitUntil:'domcontentloaded',timeout:90000});
   await check(page.frameLocator('#contract-events-contract-period-comparison'));
   await page.frameLocator('#contract-events-contract-period-comparison').getByRole('link',{name:'Contract and consumption'}).click();
   const reference=page.frameLocator('#contract-events-contract');
   await reference.getByRole('heading',{name:'Contract and consumption',exact:true}).waitFor();
   await reference.getByRole('link',{name:'Contract period comparison',exact:true}).click();
   await page.frameLocator('#contract-events-contract-period-comparison').getByRole('heading',
     {name:'Contract period comparison',exact:true}).waitFor();
   console.log('Hosted and offline priced groups, actual CLI-equivalent CSV and JSON downloads verified.');
 }finally{
   await browser?.close();
   server?.kill();
   rmSync(root,{recursive:true,force:true});
 }
})().catch(error=>{console.error(error);process.exitCode=1;});
