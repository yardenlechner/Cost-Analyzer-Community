/* Real full browser and standalone timed LPAR removal evaluations. */
const assert=require('node:assert/strict');
const {execFileSync,spawn}=require('node:child_process');
const {mkdtempSync,readFileSync,rmSync}=require('node:fs');
const {join,resolve}=require('node:path');
const {tmpdir}=require('node:os');
const {chromium}=require('playwright');

const project=resolve(__dirname,'..');
const member=(archive,name)=>execFileSync('unzip',['-p',archive,name]);

(async()=>{
 const root=mkdtempSync(join(tmpdir(),'ca-lpar-removal-hosted-'));
 const input=suffix=>join(root,'lpar-removal-'+suffix);
 const clip=join(project,'examples','lpar-removal-plan.json'), archive=join(root,'cli.zip');
 let server,browser;
 try{
   execFileSync('python3',['examples/make_lpar_removal.py',root],{cwd:project});
   execFileSync('python3',['cost_analyzer.py',input('capture.rdw'),'--model',input('model.json'),'--map',
     input('sid-map.csv'),'--lpar-removal',clip,'--out',archive],{cwd:project});
   server=spawn('python3',['-m','http.server','0','--bind','127.0.0.1'],
     {cwd:project,env:{...process.env,PYTHONUNBUFFERED:'1'}});
   const port=await new Promise((resolve,reject)=>{
     const timer=setTimeout(()=>reject(new Error('HTTP server did not start')),8000);
     server.stdout.on('data',data=>{
       const match=String(data).match(/port ([0-9]+)/);
       if(match){clearTimeout(timer);resolve(match[1]);}
     });
     server.on('error',reject);
   });
   browser=await chromium.launch({executablePath:process.env.COST_ANALYZER_TEST_BROWSER,headless:true,
     args:['--no-proxy-server']});
   const page=await browser.newPage({acceptDownloads:true});
   const origin='http://127.0.0.1:'+port;
   await page.goto(origin+'/SMF-Workbench.html');
   await page.locator('#files').setInputFiles(input('capture.rdw'));
   await page.locator('#results').waitFor({state:'visible'});
   await page.locator('#advanced > summary').click();
   await page.locator('#model').setInputFiles(input('model.json'));
   await page.locator('#full-form input[name="mapping"]').setInputFiles(input('sid-map.csv'));
   await page.locator('#full-form input[name="lpar_removal"]').setInputFiles(clip);
   await page.locator('#run-full').click();
   await page.locator('#full-links iframe[data-loaded="summary.html"]').waitFor({timeout:65000});
   const full=page.frameLocator('#full-links iframe');
   await full.getByRole('link',{name:'LPAR removal plan ↗',exact:true}).click();
   await page.locator('#full-links iframe[data-loaded="lpar-removal.html"]').waitFor();
   const save=async element=>(await Promise.all([page.waitForEvent('download'),element.click()]))[0];
   async function verify(frame) {
     await frame.getByRole('heading',{name:'LPAR removal plan',exact:true}).waitFor();
     assert.deepEqual(await frame.locator('#removal-totals tbody td').allTextContents(),['5','5','160','160']);
     const peaks=frame.locator('#removal-peaks tbody tr');
     assert.deepEqual(await peaks.first().locator('td').allTextContents(),['CPC total','117.5','85','5 / 5','5 / 5']);
     assert.deepEqual(await peaks.filter({hasText:'SHARED-SCOPE'}).locator('td').allTextContents(),
       ['Product · SHARED-SCOPE','117.5','85','5 / 5','5 / 5']);
     await frame.locator('summary').filter({hasText:'SELECTED-ONLY'}).click();
     const detail=frame.locator('details[open]').filter({hasText:'SELECTED-ONLY'});
     const crossing=await detail.locator('tbody tr').first().locator('td').allTextContents();
     assert.deepEqual(crossing.slice(3),['DEMOA1','No eligible LPARs','DEMOA1','included','80','50']);
     for(const name of ['lpar-removal.csv','lpar-removal.json','lpar-removal-input.json']) {
       const file=await save(frame.locator(`a[download="${name}"]`));
       assert.equal(file.suggestedFilename(),name);
       assert.deepEqual(readFileSync(await file.path()),member(archive,name));
     }
   }
   await verify(full);
   const zip=await save(page.locator('#full-links a[download="report.zip"]'));
   assert.deepEqual(member(await zip.path(),'lpar-removal.json'),member(archive,'lpar-removal.json'));
   const standalone='https://portable.example.invalid/Start.html';
   await page.route('**/*',route=>route.request().url()===standalone
      ? route.fulfill({body:readFileSync(join(project,'Start.html')),contentType:'text/html'})
      : route.abort());
   await page.goto(standalone+'#lpar-removal-lpar-removal',{waitUntil:'domcontentloaded',timeout:90000});
   await verify(page.frameLocator('#lpar-removal-lpar-removal'));
   await page.goto(standalone+'#lpar-clone-lpar-clone',{waitUntil:'domcontentloaded',timeout:90000});
   await page.frameLocator('#lpar-clone-lpar-clone').getByRole('heading',{name:'LPAR clone plan',exact:true}).waitFor();
   console.log('Hosted and offline removal report, pre-cutoff contribution, and exact downloads verified.');
 }finally{
   await browser?.close();
   server?.kill();
   rmSync(root,{recursive:true,force:true});
 }
})().catch(error=>{console.error(error);process.exitCode=1;});
