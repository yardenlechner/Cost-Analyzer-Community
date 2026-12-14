/* Actual full Workbench upload and portable Start contributor comparison. */
const assert = require('node:assert/strict');
const {execFileSync, spawn} = require('node:child_process');
const {mkdtempSync,readFileSync,rmSync} = require('node:fs');
const {join,resolve} = require('node:path');
const {tmpdir} = require('node:os');
const {chromium} = require('playwright');

const project=resolve(__dirname,'..');
const unpack=(archive,name)=>execFileSync('unzip',['-p',archive,name],{maxBuffer:16*1024*1024});

(async()=>{
 const temp=mkdtempSync(join(tmpdir(),'ca-contributors-hosted-'));
 const path=name=>join(temp,name);
 let server,browser;
 try{
   execFileSync('python3',['examples/make_monthly_peak_contributors_demo.py',temp],{cwd:project});
   const files=['capture.rdw','model.json','map.csv','activity.csv'].map(file=>path('contributors-'+file));
   const archive=path('cli.zip');
   execFileSync('python3',['cost_analyzer.py',files[0],'--model',files[1],'--map',files[2],'--activity',files[3],'--out',archive],{cwd:project});
   server=spawn('python3',['-m','http.server','0','--bind','127.0.0.1'],{cwd:project,env:{...process.env,PYTHONUNBUFFERED:'1'}});
   const port=await new Promise((resolve,reject)=>{
     const timer=setTimeout(()=>reject(new Error('Local report server did not start')),8000);
     server.stdout.on('data',chunk=>{
       const matched=String(chunk).match(/port ([0-9]+)/);
       if(matched){clearTimeout(timer);resolve(matched[1]);}
     });
     server.on('error',reject);
   });
   browser=await chromium.launch({executablePath:process.env.COST_ANALYZER_TEST_BROWSER,
     headless:true,args:['--no-proxy-server']});
   const page=await browser.newPage({acceptDownloads:true});
   const url=name=>'http://127.0.0.1:'+port+'/'+name;
   const download=async locator=>(await Promise.all([page.waitForEvent('download'),locator.click()]))[0];
   async function compare(frame){
     await frame.getByRole('button',{name:'MLC Monthly Summary',exact:true}).click();
     await frame.locator('#contributorComparedMonth').selectOption('2024-02');
     await frame.locator('#contributorReferenceMonth').selectOption('2024-01');
     await frame.locator('#contributorScope').selectOption(JSON.stringify(['CPC-A','DEMO-PRODUCT']));
     await frame.getByRole('cell',{name:'+50.5',exact:true}).waitFor();
     assert.match(await frame.locator('#contributorStatus').textContent(),/Comparable peak contributions/);
     const file=await download(frame.locator('#contributorCsv'));
     assert.equal(file.suggestedFilename(),'monthly-peak-contributors-2024-01-to-2024-02.csv');
     return readFileSync(await file.path());
   }
   await page.goto(url('SMF-Workbench.html'));
   await page.locator('#files').setInputFiles(files[0]);
   await page.locator('#results').waitFor({state:'visible'});
   await page.locator('#advanced > summary').click();
   await page.locator('#model').setInputFiles(files[1]);
   await page.locator('#full-form input[name=mapping]').setInputFiles(files[2]);
   await page.locator('#full-form input[name=activity]').setInputFiles(files[3]);
   await page.locator('#run-full').click();
   await page.locator('#full-links iframe[data-loaded="summary.html"]').waitFor({timeout:65000});
   const hosted=await compare(page.frameLocator('#full-links iframe'));
   const exported=await download(page.locator('#full-links a[download="report.zip"]'));
   assert.deepEqual(unpack(await exported.path(),'capacity.json'),unpack(archive,'capacity.json'));
   await page.goto(url('Start.html#monthly-contributors-summary'));
   const offline=await compare(page.frameLocator('#monthly-contributors-summary'));
   assert.deepEqual(hosted,offline);
   assert.ok(hosted.toString().includes('"+50.5","+1"'));
   console.log('Hosted and portable monthly comparison exports match and raw capacity agrees with CLI.');
 }finally{
   await browser?.close();
   server?.kill();
   rmSync(temp,{recursive:true,force:true});
 }
})().catch(error=>{console.error(error);process.exitCode=1;});
