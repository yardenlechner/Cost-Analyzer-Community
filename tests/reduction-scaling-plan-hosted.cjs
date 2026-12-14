/* Actual Workbench and portable scenario upload/download with source-bound replay. */
const assert=require('node:assert/strict');
const {spawn,execFileSync}=require('node:child_process');
const {mkdtempSync,readFileSync,rmSync}=require('node:fs');
const {join,resolve}=require('node:path');
const {tmpdir}=require('node:os');
const {chromium}=require('playwright');
const project=resolve(__dirname,'..');
const example=name=>join(project,'examples',name);
const member=(archive,name)=>execFileSync('unzip',['-p',archive,name]);
const prefix='reduction-scaling';
const names=[prefix+'.csv',prefix+'-plan.json',prefix+'-effective.csv'];

(async()=>{
 const root=mkdtempSync(join(tmpdir(),'ca-reduction-hosted-'));
 const raw=[example('synthetic70.rdw'),example('evidence89.rdw')], model=example('reductions-model.json'),
       mapping=example('synthetic70-map.csv'), credits=example('reductions.csv'),
       plan=example('demo-reduction-scaling-plan.json'), zip=join(root,'cli.zip');
 let browser,server;
 try{
   execFileSync('python3',['cost_analyzer.py',...raw,'--model',model,'--map',mapping,
     '--reductions',credits,'--reduction-scaling-plan',plan,'--out',zip],{cwd:project});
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
   await file('credits',credits);
   await file('reduction_scaling_plan',plan);
   const frame=page.frameLocator('#full-links iframe');
   async function openReport() {
     await page.locator('#run-full').click();
     await page.locator('#full-links iframe[data-loaded="summary.html"]').waitFor({timeout:65000});
     await frame.getByRole('link',{name:/Reduction scaling plan/}).click();
     await page.locator('#full-links iframe[data-loaded="reduction-scaling.html"]').waitFor();
   }
   await openReport();
   const download=async element=>(await Promise.all([page.waitForEvent('download'),element.click()]))[0];
   async function inspect(frame) {
     await frame.getByRole('heading',{name:'Reduction scaling plan',exact:true}).waitFor();
     const row=frame.locator('#scaling-peaks tbody tr:first-child');
     assert.deepEqual((await row.locator('td').allTextContents()).slice(2,7),['CPC total','155','140','143','3']);
     await frame.locator('#scaling-scope-picker').selectOption({label:'2025-01 · CPC-A · DEMO-REGISTERED'});
     await frame.locator('[data-scaling-panel]:visible svg').waitFor();
     await frame.locator('[data-scaling-panel]:visible').getByRole('cell',{name:'148',exact:true}).waitFor();
     const downloaded={};
     for(const name of names){
       const result=await download(frame.locator('a[download="'+name+'"]'));
       assert.equal(result.suggestedFilename(),name);
       downloaded[name]=await result.path();
       assert.deepEqual(readFileSync(downloaded[name]),member(zip,name));
     }
     return downloaded[prefix+'-plan.json'];
   }
   const replay=await inspect(frame);
   const archive=await download(page.locator('#full-links a[download="report.zip"]'));
   for(const name of [...names,prefix+'.json','capacity.json','adjustments.json'])
     assert.deepEqual(member(await archive.path(),name),member(zip,name));
   await file('reduction_scaling_plan',replay);
   await openReport();
   const replayArchive=await download(page.locator('#full-links a[download="report.zip"]'));
   assert.deepEqual(member(await replayArchive.path(),prefix+'.json'),member(zip,prefix+'.json'));
   await page.goto(url('Start.html#scaling-plan-summary'));
   await page.frameLocator('#scaling-plan-summary').getByRole('link',{name:/Reduction scaling plan/}).click();
   await inspect(page.frameLocator('#scaling-plan-reduction-scaling'));
   console.log('Hosted and portable scope, all three exact downloads and bound browser replay passed.');
 }finally{
   await browser?.close();
   server?.kill();
   rmSync(root,{recursive:true,force:true});
 }
})().catch(error=>{console.error(error);process.exitCode=1;});
