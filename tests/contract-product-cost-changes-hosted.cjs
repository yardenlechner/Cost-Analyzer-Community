/* Actual priced Workbench, portable Start and selected reference downloads from checked binary + ledger. */
const assert=require('node:assert/strict');
const {spawn,execFileSync}=require('node:child_process');
const {mkdtempSync,readFileSync,rmSync}=require('node:fs');
const {join,resolve}=require('node:path');
const {tmpdir}=require('node:os');
const {chromium}=require('playwright');
const project=resolve(__dirname,'..');
const ex=file=>join(project,'examples',file);
const datafile=file=>ex('demo-product-cost-changes-'+file);
const member=(archive,name)=>execFileSync('unzip',['-p',archive,name]);
const title='contract-product-cost-changes';

(async()=>{
 const root=mkdtempSync(join(tmpdir(),'ca-product-cost-changes-'));
 const zip=join(root,'cli.zip'),raw=ex('gp-control.rdw'),model=ex('committee-model.json'),map=ex('committee-job-map.csv');
 let server,browser;
 try {
   execFileSync('python3',['cost_analyzer.py',raw,'--model',model,'--map',map,'--show-prices',
     '--contract',datafile('contract.json'),'--budget',datafile('budget.csv'),
     '--contract-product-costs',datafile('detail.csv'),'--contract-product-history',datafile('history.csv'),'--out',zip],
   {cwd:project});
   const expected=(month,cpc,product)=>execFileSync('python3',['-c',`
import json, sys
from zipfile import ZipFile
from contract_product_changes import csv_bytes
with ZipFile(sys.argv[1]) as z:
    report = json.loads(z.read("contract-product-cost-changes.json"))
scope = sys.argv[3] or None
sys.stdout.buffer.write(csv_bytes(report,(r for r in report["rows"] if r["current"]["billing_month"] == sys.argv[2]
                                        and r["cpc"] == scope and r["product"] == sys.argv[4])))
`,zip,month,cpc,product],{cwd:project});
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
   const file=(name,path)=>page.locator('#full-form input[name="'+name+'"]').setInputFiles(path);
   const download=async element=>(await Promise.all([page.waitForEvent('download'),element.click()]))[0];
   const errors=[];
   page.on('pageerror',e=>errors.push(e.message));
   async function inspect(frame){
     assert.ok(await frame.locator('#product-changes-audit').isHidden());
     const ranking=frame.locator('#product-changes-ranking');
     const ranked=()=>ranking.locator('tr').evaluateAll(rows=>rows.map(tr=>Array.from(tr.cells,c=>c.textContent)));
     const choose=(id,label)=>frame.locator('#product-changes-'+id).selectOption({label});
     const selected=async(month,cpc,product)=>{
       const file=await download(frame.getByRole('button',{name:'Export selected changes CSV'}));
       assert.equal(file.suggestedFilename(),title+'-'+month+'.csv');
       assert.deepEqual(readFileSync(await file.path()),expected(month,cpc,product));
     };
     await frame.getByRole('heading',{name:'Product cost changes by billing month'}).waitFor();
     assert.deepEqual((await frame.locator('#product-changes-rows td:nth-child(2)').allTextContents()),
       ['2025-12','2025-10','2025-01']);
     assert.deepEqual(await frame.locator('#product-changes-rows td:nth-child(4)').allTextContents(),
       ['+20 DEMO','+40 DEMO','-30 DEMO']);
     assert.deepEqual(await frame.locator('#product-changes-rows td:nth-child(5)').allTextContents(),
       ['+20%','+50%','-20%']);
     assert.match(await frame.locator('#product-changes-explanation').innerText(),/Amounts alone cannot explain/);
     const check=frame.locator('#product-changes-check-rows tr');
     const db=check.filter({hasText:'DEMO-DB'}).locator('td');
     assert.deepEqual(await db.allTextContents(),['120','CPC-A · 3CPC-B · 30','2 / 2','33','87']);
     assert.deepEqual(await check.locator('th').allTextContents(),['DEMO-DB','DEMO-OS','TINY']);
     await selected('2026-01','','DEMO-DB');
     assert.deepEqual(await ranked(),[
       ['1','DEMO-DB','100 DEMO','120 DEMO','+20 DEMO','+20%'],
       ['2','DEMO-OS','-20 DEMO','-5 DEMO','+15 DEMO','-75%']]);
     await choose('window','YoY');
     assert.deepEqual(await ranked(),[['1','DEMO-DB','150 DEMO','120 DEMO','-30 DEMO','-20%']]);
     await choose('window','QoQ');
     assert.deepEqual(await ranked(),[
       ['1','DEMO-DB','80 DEMO','120 DEMO','+40 DEMO','+50%'],
       ['2','DEMO-OS','0 DEMO','-5 DEMO','-5 DEMO','—']]);
     await ranking.getByRole('button',{name:'DEMO-OS'}).click();
     assert.equal(await frame.locator(':focus').getAttribute('id'),'product-changes-product');
     assert.equal(await frame.locator('#product-changes-window').inputValue(),'QoQ');
     assert.deepEqual(await frame.locator('#product-changes-rows td:nth-child(5)').allTextContents(),['-75%','—','—']);
     assert.match(await frame.locator('#product-changes-rows tr').last().innerText(),/Product\/month not supplied/);
     await selected('2026-01','','DEMO-OS');
     await choose('window','MoM');
     await choose('month','2026-02');
     assert.deepEqual((await ranked()).map(r=>r[1]),['DEMO-DB']);
     await choose('month','2026-03');
     assert.deepEqual(await ranked(),[]);
     assert.match(await frame.locator('#product-changes-count').innerText(),/0 of 2/);
     assert.match(await frame.locator('#product-changes-current').innerText(),/Projection \(not used\)/);
     assert.deepEqual(await frame.locator('#product-changes-rows td:nth-child(4)').allTextContents(),['—','—','—']);
     assert.deepEqual((await db.allTextContents()).slice(2),['0 / 2','—','—']);
     assert.equal(await db.first().innerText(),'Projection (not used)');
     await choose('scope','CPC CPC-A');
     await choose('month','2026-02');
     assert.deepEqual(await db.allTextContents(),
       ['140','CPC-A · 4CPC-B · Product/month not supplied','1 / 2','4','—']);
     const first=frame.locator('#product-changes-rows tr[data-offset="1"]');
     assert.deepEqual((await first.locator('td').allTextContents()).slice(4,6),['≈ +33.3333%','100/3']);
     await selected('2026-02','CPC-A','DEMO-DB');
     await choose('scope','CPC CPC-B');
     await choose('month','2026-01');
     assert.deepEqual(await ranked(),[
       ['1','DEMO-DB','20 DEMO','30 DEMO','+10 DEMO','+50%'],
       ['2','TINY','3000000 DEMO','2999999 DEMO','-1 DEMO','≈ -0.0000%']]);
     await ranking.getByRole('button',{name:'TINY'}).click();
     assert.deepEqual((await first.locator('td').allTextContents()).slice(3,6),['-1 DEMO','≈ -0.0000%','-1/30000']);
     assert.equal(await db.last().innerText(),'87');
     await selected('2026-01','CPC-B','TINY');
   }
   await page.goto(url('SMF-Workbench.html'));
   await page.locator('#files').setInputFiles(raw);
   await page.locator('#results').waitFor({state:'visible'});
   await page.locator('#advanced > summary').click();
   await page.locator('#model').setInputFiles(model);
   await file('mapping',map);
   await file('contract_config',datafile('contract.json'));
   await file('budget',datafile('budget.csv'));
   await file('contract_product_costs',datafile('detail.csv'));
   await file('contract_product_history',datafile('history.csv'));
   await page.locator('#run-full').click();
   await page.waitForFunction(()=>document.querySelector('#full-status').textContent.includes('enable --show-prices'));
   assert.equal(await page.locator('#full-links').isHidden(),true);
   await page.locator('input[name="show_prices"]').check();
   await page.locator('#run-full').click();
   await page.locator('#full-links iframe[data-loaded="summary.html"]').waitFor({timeout:65000});
   const frame=page.frameLocator('#full-links iframe');
   await frame.getByRole('link',{name:/Contract and consumption/}).click();
   await page.locator('#full-links iframe[data-loaded="contract.html"]').waitFor();
   await frame.getByRole('link',{name:'Product cost changes',exact:true}).click();
   assert.equal(await frame.locator(':focus').getAttribute('id'),'product-cost-changes');
   await inspect(frame);
   await frame.getByRole('link',{name:'Software cost by product',exact:true}).click();
   const compare=id=>frame.locator('#control-'+id);
   const changes=compare('comparison').locator('tbody td');
   const summary='Control 115 → 140 (+25) · Comparable products (1 of 2) +20 · Unexplained +5';
   assert.deepEqual(await compare('from').locator('option').allTextContents(),['2026-01','2026-02']);
   assert.equal(await compare('summary').textContent(),summary);
   assert.deepEqual(await changes.allTextContents(),[
     'DEMO-DB','120','140','+20','DEMO-OS','-5','Unknown amount','Unavailable']);
   await compare('product').selectOption({label:'DEMO-OS'});
   assert.deepEqual(await changes.allTextContents(),['DEMO-OS','-5','Unknown amount','Unavailable']);
   assert.equal(await compare('summary').textContent(),summary);
   await compare('from').selectOption('2026-02');
   assert.equal(await changes.count(),0);
   assert.match(await compare('summary').textContent(),/distinct/);
   await compare('to').selectOption('2026-01');
   assert.equal(await compare('summary').textContent(),
     'Control 140 → 115 (-25) · Comparable products (1 of 2) -20 · Unexplained -5');
   const archive=await download(page.locator('#full-links a[download="report.zip"]'));
   for(const name of [title+'.csv',title+'.json','contract-product-costs.csv','contract-product-cost-to-date.csv','contract-variance.csv'])
     assert.deepEqual(member(await archive.path(),name),member(zip,name));
   async function inspectPeak(source,target,gap=false){
     const link=source.getByRole('link',{name:'Inspect monthly peak and LPAR contributors'});
     assert.equal(await link.getAttribute('href'),'summary.html#monthly?usage=2024-02&cpc=CPC-A&product=AT-TIER');
     await link.click();
     await target.locator('#monthSeriesDetailTitle:focus').waitFor({timeout:30000});
     assert.equal(await target.locator('#usageMonth').inputValue(),'2024-02');
     assert.deepEqual(await target.locator('#monthCpcs :checked').evaluateAll(items=>items.map(i=>i.value)),['CPC-A']);
     for(const id of ['monthPricingScope','monthChartScope','monthSeriesScope','contributorScope'])
       assert.equal(await target.locator('#'+id).inputValue(),JSON.stringify(['CPC-A','AT-TIER']));
     assert.match(await target.locator('#monthSeriesDetailTitle').innerText(),/AT-TIER · 2024-03-01 23:00:00 · First eligible peak/);
     assert.deepEqual(await target.locator('#monthSeriesDetail tbody tr').filter({hasText:'DEMOA1'}).locator('td').allTextContents(),
       ['DEMOA1','Active and eligible','11','11','Yes']);
     const coverage=await target.locator('#monthSeriesCoverage').innerText();
     assert.match(coverage,gap?/695\/696 rankable hours.*1 missing capacity.*cannot verify a charge/:/696\/696 rankable hours · Gaps: None/);
   }
   const audit=view=>view.locator('#product-changes-audit-rows');
   const auditRows=view=>audit(view).locator('tr').evaluateAll(rows=>rows.map(r=>Array.from(r.cells,c=>c.textContent)));
   const aprilMatch=['2024-04','CPC-A','AT-TIER','2024-01','Site scenario','120','120','0','Match'];
   const mayBasis=['2024-05','CPC-A','AT-TIER','2024-02','Site renewal'];
   async function inspectUsage(view){
     assert.deepEqual(await auditRows(view),[aprilMatch,[...mayBasis,'139.25','139.25','0','Match']]);
     assert.equal(await view.locator('#product-changes-audit-count').innerText(),'DEMO · Matches 2 · Differences 0 · Unavailable 0');
     const info=view.locator('#product-changes-explanation');
     assert.match(await info.innerText(),/2024-04 billed 120 DEMO · Day-2 usage 2024-01 · 10 MSU · Site scenario/);
     assert.match(await info.innerText(),/2024-05 billed 139.25 DEMO · Day-2 usage 2024-02 · 11 MSU · Site renewal/);
     assert.match(await info.innerText(),/prior tariff 123 DEMO · Quantity [+]3 DEMO · Tariff [+]16.25 DEMO · Total [+]19.25 DEMO/);
     assert.match(await info.innerText(),/Tariff-first scenario · Prior peak at current tariff 135[.]00 DEMO · Tariff [+]15 DEMO · Quantity [+]4[.]25 DEMO · Total [+]19[.]25 DEMO/);
     const csv=await download(view.getByRole('button',{name:'Export selected changes CSV'}));
     const selected=readFileSync(await csv.path(),'utf8');
     assert.match(selected,/,prior_at_current_tariff,tariff_first_tariff_effect,tariff_first_quantity_effect\r\n/);
     assert.match(selected,/,123,3,16[.]25,135[.]00,15,4[.]25\r\n/);
     await view.locator('#product-changes-window').selectOption('QoQ');
     assert.equal(await info.innerText(),'Two known actual charges are required.');
     await view.locator('#product-changes-window').selectOption('MoM');
     await view.locator('#product-changes-month').selectOption('2024-04');
     assert.equal(await info.innerText(),'Two known actual charges are required.');
   }
   async function loadMappedInputs(...flags){
     execFileSync('python3',['examples/make_base_tier_pricing_demo.py',root,...flags],{cwd:project});
     await page.goto(url('SMF-Workbench.html'));
     await page.locator('#files').setInputFiles(join(root,'base-tier-monthly.rdw'));
     await page.locator('#results').waitFor({state:'visible'});
     await page.locator('#advanced > summary').click();
     await page.locator('#model').setInputFiles(join(root,'base-tier-monthly-model.json'));
     await file('mapping',ex('synthetic70-map.csv'));
     await file('activity',join(root,'base-tier-activity.csv'));
     await file('contract_config',ex('demo-product-usage-contract.json'));
     await file('budget',ex('demo-product-usage-budget.csv'));
     await file('contract_product_history',ex('demo-product-usage-history.csv'));
     await page.locator('input[name="show_prices"]').check();
   }
   await loadMappedInputs();
   async function runMappedReport(){
     await page.locator('#run-full').click();
     await page.locator('#full-links iframe[data-loaded="summary.html"]').waitFor({timeout:65000});
     await frame.getByRole('link',{name:/Contract and consumption/}).click();
     await page.locator('#full-links iframe[data-loaded="contract.html"]').waitFor();
     await frame.getByRole('link',{name:'Product cost changes',exact:true}).click();
   }
   await runMappedReport();
   await inspectUsage(frame);
   await frame.locator('#product-changes-month').selectOption('2024-05');
   await inspectPeak(frame,frame);
   const [header,april,may]=readFileSync(ex('demo-product-usage-history.csv'),'utf8').split(/\r?\n/);
   await file('contract_product_history',{name:'difference.csv',mimeType:'text/csv',
     buffer:Buffer.from([header,april,may.replace('139.25','140'),april.replace('120','').replace('04,','06,'),
       may.replace('05,','07,').replace('actual','projected'),'2024-05,OTHER,DEMO,actual,4,Demo-Site,Demo-MLC,',
       '2024-05,UNLINKED,DEMO,actual,9,Demo-Site,Demo-MLC,CPC-A'].join('\n'))});
   await runMappedReport();
   assert.deepEqual(await auditRows(frame),[aprilMatch,[...mayBasis,'140','139.25','+0.75','Difference']]);
   assert.equal(await frame.locator('#product-changes-audit-count').innerText(),'DEMO · Matches 1 · Differences 1 · Unavailable 0');
   await frame.locator('#product-changes-month').selectOption('2024-04');
   await frame.locator('#product-changes-window').selectOption('YoY');
   await audit(frame).getByRole('button',{name:'2024-05'}).click();
   assert.equal(await frame.locator(':focus').getAttribute('id'),'product-changes-product');
   assert.equal(await frame.locator('#product-changes-window').inputValue(),'YoY');
   assert.match(await frame.locator('#product-changes-current').innerText(),/2024-05 · CPC CPC-A · AT-TIER · Actual · 140 DEMO/);
   assert.match(await frame.locator('#product-changes-tariff').innerText(),/Actual minus model [+]0.75 DEMO/);
   for(const [amount,difference] of [['139.25','0'],['140','+0.75']]){
     await file('contract_product_history',{name:'may.csv',mimeType:'text/csv',
       buffer:Buffer.from(header+'\n'+may.replace('139.25',amount)+'\n')});
     await runMappedReport();
     assert.equal((await auditRows(frame)).length,1);
     const check=frame.locator('#product-changes-tariff');
     assert.match(await frame.locator('#product-changes-current').innerText(),new RegExp('Actual · '+amount+' DEMO'));
     assert.match(await check.innerText(),/Day-2 usage 2024-02 · 11 MSU before reductions · Site renewal/);
     assert.ok((await check.innerText()).includes('Modeled 139.25 DEMO · Actual minus model '+difference+' DEMO'));
     assert.equal(await frame.locator('#product-changes-explanation').innerText(),'Two known actual charges are required.');
     const csv=await download(frame.getByRole('button',{name:'Export selected changes CSV'}));
     const lines=readFileSync(await csv.path(),'utf8').trimEnd().split(/\r?\n/);
     assert.match(lines[0],/current_actual_minus_model/);
     assert.equal(lines.length,4);
     for(const line of lines.slice(1))assert.ok(line.endsWith(',139.25,'+difference.replace('+','')+',,,,,,'));
     await frame.locator('#product-changes-month').selectOption('2024-04');
     assert.equal(await check.textContent(),'');
     assert.equal(await frame.locator('#product-changes-peak').count(),0);
   }
   const noMap=JSON.parse(readFileSync(join(root,'base-tier-monthly-model.json')));
   delete noMap.billing_months['2024-02'];
   await page.locator('#model').setInputFiles({name:'no-map.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(noMap))});
   await runMappedReport();
   assert.match(await frame.locator('#product-changes-tariff').innerText(),/billing month not mapped/);
   assert.equal(await frame.locator('#product-changes-peak').count(),0);
   assert.deepEqual(await auditRows(frame),[['2024-05','CPC-A','AT-TIER','—','—','140','—','—','Unavailable · billing month not mapped']]);
   await loadMappedInputs('--gap');
   await runMappedReport();
   assert.match(await frame.locator('#product-changes-tariff').innerText(),/Comparison unavailable · incomplete usage coverage/);
   assert.deepEqual(await auditRows(frame),[aprilMatch,[...mayBasis,'139.25','—','—','Unavailable · incomplete usage coverage']]);
   assert.equal(await frame.locator('#product-changes-audit-count').innerText(),'DEMO · Matches 1 · Differences 0 · Unavailable 1');
   await inspectPeak(frame,frame,true);
   await page.goto(url('Start.html#contract-product-changes'),{waitUntil:'domcontentloaded'});
   await page.context().setOffline(true);
   await inspect(page.frameLocator('#contract-product-changes'));
   await page.locator('nav a[href="#contract-product-usage"]').click();
   const portable=page.frameLocator('#contract-product-usage');
   await inspectUsage(portable);
   await portable.locator('#product-changes-month').selectOption('2024-05');
   const detail=portable.frameLocator('#usage-detail iframe');
   await inspectPeak(portable,detail);
   assert.equal(await detail.locator('#monthPdf').isHidden(),true);
   const back=portable.getByRole('button',{name:'Back to charge'});
   await back.click();
   await portable.locator('#usage-detail').waitFor({state:'hidden'});
   assert.equal(await portable.locator('#product-changes-month').inputValue(),'2024-05');
   await portable.locator('#product-changes-month').selectOption('2024-04');
   await portable.locator('#product-changes-peak').click();
   await detail.locator('#monthSeriesDetailTitle:focus').waitFor();
   assert.equal(await detail.locator('#usageMonth').inputValue(),'2024-01');
   assert.match(await detail.locator('#monthSeriesDetailTitle').innerText(),/AT-TIER · 2024-02-01 23:00:00 · First eligible peak/);
   await back.click();
   await portable.locator('#usage-detail').waitFor({state:'hidden'});
   assert.deepEqual(errors,[]);
   console.log('Price gate, prior billing references, negative rounded zero, exact hosted and offline selected downloads passed.');
 }finally{
   await browser?.close();
   server?.kill();
   rmSync(root,{recursive:true,force:true});
 }
})().catch(error=>{console.error(error);process.exitCode=1;});
