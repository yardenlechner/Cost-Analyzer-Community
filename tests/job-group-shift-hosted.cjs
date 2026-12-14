/* Real Pyodide upload/replay and one compact portable Shift pane. */
const assert=require('node:assert/strict');
const {spawn,execFileSync}=require('node:child_process');
const {mkdtempSync,readFileSync,rmSync,writeFileSync}=require('node:fs');
const {join,resolve}=require('node:path');
const {tmpdir}=require('node:os');
const {chromium}=require('playwright');
const project=resolve(__dirname,'..');
const locate=(suffix)=>join(project,'examples','job-group-'+suffix);
const member=(zip,file)=>execFileSync('unzip',['-p',zip,file],{maxBuffer:16*1024*1024});
const placement='job-group-shift-placement.csv', replay='job-group-plan-input.json';
const csv='job-group-plan.csv', audit='job-group-plan.json';

(async()=>{
 const tmp=mkdtempSync(join(tmpdir(),'ca-job-group-shift-browser-')), normal=join(tmp,'normal.zip');
 let browser,server;
 try{
   execFileSync('python3',['cost_analyzer.py',locate('capture.rdw'),'--model',locate('model.json'),
     '--map',locate('sid-map.csv'),'--workload-job-map',locate('workload-map.csv'),'--job-group-plan',locate('shift.json'),
     '--out',normal],{cwd:project});
   const plan=JSON.parse(readFileSync(locate('shift.json'),'utf8'));
   plan.shift.hours=-3;
   const outside=join(tmp,'outside.json');
   writeFileSync(outside,JSON.stringify(plan));
   server=spawn('python3',['-m','http.server','0','--bind','127.0.0.1'],{
      cwd:project,env:{...process.env,PYTHONUNBUFFERED:'1'}});
   const port=await new Promise((yes,no)=>{
     const timer=setTimeout(()=>no(new Error('HTTP server did not start')),8000);
     server.stdout.on('data',data=>{const m=String(data).match(/port ([0-9]+)/);
       if(m){clearTimeout(timer);yes(m[1]);}});
     server.on('error',no);
   });
   const origin='http://127.0.0.1:'+port;
   browser=await chromium.launch({executablePath:process.env.COST_ANALYZER_TEST_BROWSER,
     headless:true,args:['--no-proxy-server']});
   const page=await browser.newPage({acceptDownloads:true}), errors=[];
   page.on('pageerror',e=>errors.push(e.message));
   const download=async element=>(await Promise.all([page.waitForEvent('download'),element.click()]))[0];
   const slot='#full-links iframe', frame=page.frameLocator(slot);
   await page.goto(origin+'/SMF-Workbench.html',{waitUntil:'domcontentloaded'});
   await page.locator('#files').setInputFiles(locate('capture.rdw'));
   await page.locator('#results').waitFor({state:'visible'});
   await page.locator('#advanced > summary').click();
   const input=(name)=>page.locator('#full-form input[name="'+name+'"]');
   for(const [field,suffix] of Object.entries({model:'model.json',mapping:'sid-map.csv',
       workload_job_map:'workload-map.csv',job_group_plan:'shift.json'}))
      await input(field).setInputFiles(locate(suffix));
   async function open(html){
     await page.locator('#run-full').click();
     await page.locator(slot+'[data-loaded="summary.html"]').waitFor({timeout:60000});
     await frame.getByRole('link',{name:/Job\/STC group shift/}).click();
     await frame.locator('#shift-status').waitFor();
     if(html) assert.match(await frame.locator('#shift-status').innerText(),html);
   }
   async function exports(view){
     const result={};
     for(const [filename,caption] of [[placement,'Download selected shift placement CSV'],
          [replay,'Download bound replay input'],[csv,'Download workload bucket CSV']]){
       const file=await download(view.getByRole('link',{name:caption,exact:true}));
       assert.equal(file.suggestedFilename(),filename);
       result[filename]=await file.path();
       assert.deepEqual(readFileSync(result[filename]),member(normal,filename));
     }
     return result;
   }
   await open(/40 million SU removed.*40 million SU placed/);
   assert.match(await frame.getByRole('row').filter({hasText:'102.5'}).first().innerText(),/102\.5/);
   assert.match(await frame.locator('#shift-placement').innerText(),/40 in eligible hours, 0 outside/);
   const downloads=await exports(frame);
   await input('job_group_plan').setInputFiles(downloads[replay]);
   await open(/evaluated/);
   const whole=await download(page.locator('#full-links a[download="report.zip"]'));
   assert.deepEqual(member(await whole.path(),audit),member(normal,audit));
   await input('job_group_plan').setInputFiles(outside);
   await open(/blocked.*No part/);
   assert.match(await frame.locator('#shift-placement').innerText(),/34 in eligible hours, 6 outside/);
   assert.match(await frame.getByText('shift_target:outside_horizon',{exact:true}).innerText(),/outside_horizon/);
   await page.goto(origin+'/Start.html#job-group-summary',{waitUntil:'domcontentloaded'});
   await page.context().setOffline(true);
   const captured=page.frameLocator('#job-group-summary');
   assert.ok((await page.locator('#job-group-summary').boundingBox()).height >= 400);
   const offline=page.frameLocator('#job-shift-job-group-plan');
   await captured.getByRole('link',{name:/Job\/STC group shift/}).click();
   await offline.locator('#shift-status').waitFor();
   await exports(offline);
   await offline.getByRole('link',{name:/Captured baseline Capacity/}).click();
   await captured.getByRole('link',{name:/Job\/STC group shift/}).waitFor();
   assert.deepEqual(errors,[]);
   console.log('Signed hosted shift, blocked horizon, exact scoped downloads/replay, and two-way compact portable flow passed.');
 }finally{
   await browser?.close();server?.kill();rmSync(tmp,{recursive:true,force:true});
 }
})().catch(error=>{console.error(error);process.exitCode=1;});
