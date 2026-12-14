/* Actual CSV and PNG files from a normal CLI report, hosted Workbench and offline Start. */
const assert=require('node:assert/strict');
const {execFileSync,spawn}=require('node:child_process');
const {mkdtempSync,readFileSync,rmSync}=require('node:fs');
const {tmpdir}=require('node:os');
const {join,resolve}=require('node:path');
const {chromium}=require('playwright');
const project=resolve(__dirname,'..');
const product='=R&D "Équipe", DB2', lpar='=B, "café"';
const clock=hour=>'2025-02-02T'+hour+':00:00';

function rows(bytes){
 return JSON.parse(execFileSync('python3',['-c',
  'import csv,io,json,sys; print(json.dumps(list(csv.DictReader(io.StringIO(sys.stdin.buffer.read().decode("utf-8-sig"))))))'],
  {input:bytes,encoding:'utf8'}));
}

(async()=>{
 const tmp=mkdtempSync(join(tmpdir(),'ca-chart-export-')), asset=name=>join(tmp,'chart-export.'+name);
 const zip=join(tmp,'cli.zip'), env={...process.env,PYTHONDONTWRITEBYTECODE:'1',PYTHONUNBUFFERED:'1'};
 let server,browser;
 try{
   execFileSync('python3',['examples/make_monthly_chart_export_demo.py',tmp],{cwd:project,env});
   execFileSync('python3',['cost_analyzer.py',asset('rdw'),'--model',asset('json'),'--map',asset('map.csv'),
       '--activity',asset('activity.csv'),'--out',zip],{cwd:project,env});
   const cli=execFileSync('unzip',['-p',zip,'summary.html']);
   server=spawn('python3',['-m','http.server','0','--bind','127.0.0.1'],{cwd:project,env});
   const port=await new Promise((resolve,reject)=>{
     const timeout=setTimeout(()=>reject(Error('HTTP server did not start')),10000);
     server.stdout.on('data',d=>{const m=String(d).match(/port (\d+)/);if(m){clearTimeout(timeout);resolve(m[1])}});
     server.on('error',reject);
   });
   browser=await chromium.launch({executablePath:process.env.COST_ANALYZER_TEST_BROWSER,
     headless:true,args:['--no-proxy-server']});
   const context=await browser.newContext({acceptDownloads:true,timezoneId:'Pacific/Auckland'});
   const origin='http://127.0.0.1:'+port;
   await context.route(origin+'/cli-chart-test.html',route=>route.fulfill({contentType:'text/html; charset=utf-8',body:cli}));
   const page=await context.newPage(), errors=[];
   page.on('pageerror',error=>errors.push(error.message));

   async function download(ui,selector,filename){
     const pending=page.waitForEvent('download',{timeout:12000});
     await ui.locator(selector).click();
     const item=await pending;
     assert.equal(item.suggestedFilename(),filename);
     return readFileSync(await item.path());
   }
   const select=(ui,cpc,name=product)=>ui.locator('#monthSeriesScope').selectOption(JSON.stringify([cpc,name]));
   const csv=(ui,month='2025-02',cpc='CPC-A')=>download(ui,'#monthSeriesCsv',`mlc-product-lpar-${month}-${cpc}.csv`);
   const png=(ui,month='2025-02',cpc='CPC-A')=>download(ui,'#monthSeriesPng',`mlc-product-lpar-${month}-${cpc}.png`);
   async function pixels(bytes){
     assert.equal(bytes.subarray(0,8).toString('hex'),'89504e470d0a1a0a');
     return page.evaluate(async text=>{
       const png=Uint8Array.from(atob(text),ch=>ch.charCodeAt(0));
       const image=await createImageBitmap(new Blob([png],{type:'image/png'}));
       const canvas=document.createElement('canvas');
       canvas.width=image.width;canvas.height=image.height;
       const ctx=canvas.getContext('2d');ctx.drawImage(image,0,0);
       const colors={blue:0,teal:0,pink:0}, rgba=ctx.getImageData(0,0,image.width,image.height).data;
       for(let i=0;i<rgba.length;i+=4) {
         const key=(rgba[i]<<16)+(rgba[i+1]<<8)+rgba[i+2];
         if(key===0x153e5a)colors.blue++;
         if(key===0x00746c)colors.teal++;
         if(key===0xbb175c)colors.pink++;
       }
       return {width:image.width,height:image.height,...colors};
     },bytes.toString('base64'));
   }
   async function openFebruary(ui){
     await ui.locator('nav button[data-view="monthly"]').click();
     await ui.locator('#usageMonth').selectOption('2025-02');
     await ui.getByRole('heading',{name:'Usage month 2025-02',exact:true}).waitFor();
     await select(ui,'CPC-A');
   }
   async function productChecks(ui){
     await openFebruary(ui);
     const legend=await ui.locator('#monthSeriesLegend li').allTextContents();
     assert.deepEqual(legend,['Raw product total','Eligible product total',lpar,'A1']);
     const bytes=await csv(ui), initial=rows(bytes);
     assert.equal(bytes.subarray(0,3).toString('hex'),'efbbbf');
     assert.ok(bytes.toString().endsWith('\r\n'));
     assert.equal(initial.length,20);
     assert.deepEqual(initial.slice(0,4).map(r=>[r.series_order,r.series_kind,r.series_name,r.state,r.value_msu]),[
       ['1','product_raw','Raw product total','partially_excluded','155.25'],
       ['2','product_eligible','Eligible product total','partially_excluded','55'],
       ['3','lpar_eligible',"'"+lpar,'active_eligible','55'],
       ['4','lpar_eligible','A1','excluded','']
     ]);
     assert.ok(initial.every(r=>r.usage_month==='2025-02'&&r.usage_period==='bmc'&&r.cpc==='CPC-A'&&
       r.chart_product==="'"+product&&r.series_product==="'"+product&&r.period_start_local===clock('00')&&
       r.period_end_local_exclusive==='2025-03-02T00:00:00'));
     const values=(list,hour)=>list.filter(r=>r.hour_local===clock(hour)).map(r=>[r.state,r.value_msu]);
     assert.deepEqual(values(initial,'01'),[['fully_excluded','145'],['fully_excluded',''],['excluded',''],['excluded','']]);
     assert.deepEqual(values(initial,'02'),Array(4).fill(['missing_capacity','']));
     assert.deepEqual(values(initial,'03'),[['observed','0'],['observed','0'],['active_eligible','0'],['active_eligible','0']]);
     assert.equal(initial.at(-4).value_msu,'1230.25');

     await ui.locator('#monthLocale').selectOption('fr-FR');
     await ui.getByText(/Reporting format fr-FR/).waitFor();
     const french=rows(await csv(ui));
     assert.deepEqual(french.map(r=>[r.hour_local,r.value_msu,r.state]),initial.map(r=>[r.hour_local,r.value_msu,r.state]));
     assert.equal(french.at(-4).value_display,'1\u202f230,25');
     assert.equal(french[0].hour_display,'02/02/2025 00:00:00 site local');
     assert.equal(french[0].report_locale,'fr-FR');

     const withFiles=await png(ui), present=await pixels(withFiles);
     assert.ok(present.width>=1920&&present.height>480&&present.blue>100&&present.teal>100&&present.pink>100,JSON.stringify(present));
     const member=ui.locator('#monthSeriesLpars input').first();
     assert.equal(await member.inputValue(),lpar);
     await member.uncheck();
     const hidden=rows(await csv(ui));
     assert.ok(hidden.every(r=>r.series_lpar!=="'"+lpar));
     assert.deepEqual(values(hidden,'00'),[['partially_excluded','155.25'],['partially_excluded','55'],['excluded','']]);
     const after=await png(ui), absent=await pixels(after);
     assert.equal(absent.teal,0,JSON.stringify(absent));
     assert.ok(absent.pink>100&&absent.blue>100);
     assert.notDeepEqual(after,withFiles);

     await select(ui,'CPC-B');
     const other=rows(await csv(ui,'2025-02','CPC-B'));
     assert.ok(other.every(r=>r.cpc==='CPC-B'));
     assert.deepEqual(values(other,'01'),[['observed','0'],['active_eligible','0']]);
     await ui.locator('#usageMonth').selectOption('2025-01');
     await ui.getByRole('heading',{name:'Usage month 2025-01',exact:true}).waitFor();
     await select(ui,'CPC-B');
     const previous=rows(await csv(ui,'2025-01','CPC-B'));
     assert.deepEqual(previous.map(r=>[r.usage_month,r.hour_local,r.value_msu]),
       [['2025-01','2025-02-01T23:00:00','40'],['2025-01','2025-02-01T23:00:00','40']]);
     return bytes;
   }
   async function cpcChecks(ui){
     await openFebruary(ui);
     await ui.locator('#monthLocale').selectOption('');
     await ui.locator('#monthFormatNote').waitFor({state:'hidden'});
     await ui.locator('#monthCpcSeriesScope').selectOption('CPC-A');
     const cpcCsv=(name='CPC-A')=>download(ui,'#monthCpcSeriesCsv',`mlc-cpc-products-2025-02-${name}.csv`);
     const cpcPng=()=>download(ui,'#monthCpcSeriesPng','mlc-cpc-products-2025-02-CPC-A.png');
     const paths=ui.locator('#monthCpcSeriesChart path'), legend=ui.locator('#monthCpcSeriesLegend li');
     assert.deepEqual(await legend.allTextContents(),['Raw CPC total',product+' · raw',product+' · eligible','OVERLAP · raw']);
     const amount=await cpcCsv(), baseline=rows(amount);
     const values=(list,hour)=>list.filter(r=>r.hour_local===clock(hour)).map(r=>[r.series_kind,r.state,r.value_msu]);
     assert.equal(baseline.length,20);
     assert.deepEqual(baseline.slice(0,4).map(r=>r.series_order),['1','2','3','4']);
     assert.ok(baseline.every(r=>r.cpc==='CPC-A'&&r.chart_product===''&&r.usage_month==='2025-02'));
     assert.deepEqual(values(baseline,'00'),[
       ['cpc_raw','observed','155.25'],['product_raw','partially_excluded','155.25'],
       ['product_eligible','partially_excluded','55'],['product_raw','observed','100.25']
     ]);
     assert.deepEqual(values(baseline,'01'),[
       ['cpc_raw','observed','145'],['product_raw','fully_excluded','145'],
       ['product_eligible','fully_excluded',''],['product_raw','observed','80']
     ]);
     assert.deepEqual(values(baseline,'02').map(r=>r.slice(1)),Array(4).fill(['missing_capacity','']));
     const rawPath=await paths.first().getAttribute('d');
     const image=await pixels(await cpcPng());
     assert.ok(image.blue>100&&image.teal>100,JSON.stringify(image));
     await ui.locator('#monthCpcSeriesProducts label').filter({hasText:'R&D'}).locator('input').uncheck();
     const kept=rows(await cpcCsv());
     assert.deepEqual(await legend.allTextContents(),['Raw CPC total','OVERLAP · raw']);
     assert.deepEqual(values(kept,'00'),[['cpc_raw','observed','155.25'],['product_raw','observed','100.25']]);
     assert.equal(await paths.first().getAttribute('d'),rawPath);
     assert.equal((await pixels(await cpcPng())).teal,0);
     await ui.locator('#monthCpcSeriesProducts label').filter({hasText:'OVERLAP'}).locator('input').uncheck();
     assert.ok(rows(await cpcCsv()).every(r=>r.series_kind==='cpc_raw'));
     await ui.locator('#monthCpcSeriesScope').selectOption('CPC-B');
     const remote=rows(await cpcCsv('CPC-B'));
     assert.deepEqual(values(remote,'01'),[['cpc_raw','observed','0'],['product_raw','observed','0'],['product_raw','known_inactive','0']]);
     return amount;
   }

   await page.goto(origin+'/cli-chart-test.html');
   const cliCsv=await productChecks(page);
   const cliCpcCsv=await cpcChecks(page);
   await page.goto(origin+'/SMF-Workbench.html');
   await page.locator('#files').setInputFiles(asset('rdw'));
   await page.locator('#results').waitFor({state:'visible'});
   await page.locator('#advanced > summary').click();
   await page.locator('#model').setInputFiles(asset('json'));
   await page.locator('#full-form input[name="mapping"]').setInputFiles(asset('map.csv'));
   await page.locator('#full-form input[name="activity"]').setInputFiles(asset('activity.csv'));
   await page.locator('#run-full').click();
   await page.locator('#full-links iframe[data-loaded="summary.html"]').waitFor({timeout:65000});
   const hosted=page.frameLocator('#full-links iframe');
   assert.deepEqual(await productChecks(hosted),cliCsv);
   assert.deepEqual(await cpcChecks(hosted),cliCpcCsv);

   await page.goto(origin+'/Start.html#two-summary');
   await context.setOffline(true);
   const offline=page.frameLocator('#two-summary');
   await offline.locator('nav button[data-view="monthly"]').click();
   await select(offline,'CPC-A','DEMO-REGISTERED');
   const offlineRows=rows(await csv(offline,'2025-01'));
   assert.ok(offlineRows.some(r=>r.hour_local==='2025-01-10T10:00:00'&&r.series_kind==='product_raw'&&r.value_msu==='155'));
   assert.ok((await pixels(await png(offline,'2025-01'))).blue>100);
   await offline.locator('#monthCpcSeriesScope').selectOption('CPC-A');
   const offlineCpc=rows(await download(offline,'#monthCpcSeriesCsv','mlc-cpc-products-2025-01-CPC-A.csv'));
   assert.ok(offlineCpc.some(r=>r.hour_local==='2025-01-10T10:00:00'&&r.series_kind==='cpc_raw'&&r.value_msu==='155'));
   assert.ok((await pixels(await download(offline,'#monthCpcSeriesPng','mlc-cpc-products-2025-01-CPC-A.png'))).blue>100);
   assert.deepEqual(errors,[]);
   console.log('CLI, hosted and offline visible chart CSV and raster PNG passed with localized labels and exact values.');
 }finally{
   await browser?.close();server?.kill();rmSync(tmp,{recursive:true,force:true});
 }
})().catch(error=>{console.error(error);process.exitCode=1;});
