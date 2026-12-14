/* Real hosted upload, multicpc focus, exact selected CSV, and portable demo. */
const assert=require('node:assert/strict');
const {spawn,execFileSync}=require('node:child_process');
const {mkdtempSync,readFileSync,rmSync}=require('node:fs');
const {join,resolve}=require('node:path');
const {tmpdir}=require('node:os');
const {chromium}=require('playwright');
const project=resolve(__dirname,'..');
const example=name=>join(project,'examples',name);
const report='contract-cpc-summary';
const member=(archive,name)=>execFileSync('unzip',['-p',archive,name],{maxBuffer:16*1024*1024});

(async()=>{
 const root=mkdtempSync(join(tmpdir(),'ca-cpc-summary-hosted-'));
 const file=name=>join(root,name);
 const raw=file('cpc-trend.rdw'), model=file('cpc-trend.json'), mapping=file('cpc-trend.csv'),
       projection=example('demo-cpc-peak-projections.csv'), zip=file('cli.zip');
 let browser,server;
 try{
   execFileSync('python3',['examples/make_contract_cpc_summary_demo.py',root],{cwd:project});
   execFileSync('python3',['cost_analyzer.py',raw,'--model',model,'--map',mapping,
     '--contract-cpc-summary','--cpc-peak-projections',projection,'--out',zip],{cwd:project});
   const selected=execFileSync('python3',['-c',[
     'import sys,json,zipfile',
     'from contract_cpc_summary import csv_bytes',
     'with zipfile.ZipFile(sys.argv[1]) as z:',
     '  r=json.loads(z.read("contract-cpc-summary.json"))',
     '  r["rows"]=[row for row in r["rows"] if row["cpc"] in {"CPC-A","CPC-B"}]',
     'sys.stdout.buffer.write(csv_bytes(r))'
   ].join('\n'),zip],{cwd:project});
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
   await page.locator('#full-form input[name="mapping"]').setInputFiles(mapping);
   await page.locator('#full-form input[name="cpc_peak_projections"]').setInputFiles(projection);
   await page.locator('#full-form input[name="contract_cpc_summary"]').check();
   await page.locator('#run-full').click();
   await page.locator('#full-links iframe[data-loaded="summary.html"]').waitFor({timeout:65000});
   const frame=page.frameLocator('#full-links iframe');
   await frame.getByRole('link',{name:/Contract CPC summary/}).click();
   await page.locator('#full-links iframe[data-loaded="contract-cpc-summary.html"]').waitFor();
   const download=async element=>(await Promise.all([page.waitForEvent('download'),element.click()]))[0];
   async function compare(frame) {
     await frame.getByRole('checkbox',{name:'CPC-C',exact:true}).uncheck();
     assert.deepEqual(await frame.locator('[data-cpc-panel]:visible h2').allTextContents(),['CPC-A','CPC-B']);
     const point=frame.getByRole('link',{name:'2024-04 · Observed raw peak · 100 MSU/h',exact:true});
     await point.click();
     assert.equal(await frame.locator('tr:focus').getAttribute('id'),'cpc-billing-0-0');
     await frame.getByRole('link',{name:'2024-04 · Site-supplied projection · 0 MSU/h',exact:true}).waitFor();
     return readFileSync(await (await download(frame.locator('#contract-cpc-selected-csv'))).path());
   }
   assert.deepEqual(await compare(frame),selected);
   assert.deepEqual(readFileSync(await (await download(frame.locator('a[download="contract-cpc-summary.csv"]'))).path()),
                    member(zip,report+'.csv'));
   const archive=await download(page.locator('#full-links a[download="report.zip"]'));
   for(const name of [report+'.csv',report+'.json','capacity.json'])
     assert.deepEqual(member(await archive.path(),name),member(zip,name));
   await page.goto(url('Start.html#contract-cpc-summary'));
   await page.frameLocator('#contract-cpc-summary').getByRole('link',{name:/Contract CPC summary/}).click();
   assert.deepEqual(await compare(page.frameLocator('#contract-cpc-contract-cpc-summary')),selected);
   console.log('Hosted and portable multi-CPC selection, chart focus, and exact selected/all CSVs passed.');
 }finally{
   await browser?.close();
   server?.kill();
   rmSync(root,{recursive:true,force:true});
 }
})().catch(error=>{console.error(error);process.exitCode=1;});
