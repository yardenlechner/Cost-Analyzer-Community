/* Real Workbench and offline Start agree with the normal CLI for exact tied-hour downloads. */
const assert=require('node:assert/strict');
const {spawn,execFileSync}=require('node:child_process');
const {mkdtempSync,readFileSync,rmSync}=require('node:fs');
const {join,resolve}=require('node:path');
const {tmpdir}=require('node:os');
const {chromium}=require('playwright');
const project=resolve(__dirname,'..'), prefix='monthly-container-peaks';
const member=(zip,name)=>execFileSync('unzip',['-p',zip,name]);
const mapping=join(project,'examples/tenant-report-classes-map.csv');
const cpc='3931-02-0000000000000001', product='DEMO <REGISTERED>';
const ten='2025-01-10T10:00:00', eleven='2025-01-10T11:00:00';

(async()=>{
 const root=mkdtempSync(join(tmpdir(),'ca-monthly-container-hosted-'));
 const zip=join(root,'cli.zip');
 const sample=join(root,'monthly-container-demo');
 let browser,server;
 try {
   execFileSync('python3',['examples/make_monthly_container_peaks_demo.py',root],{cwd:project});
   execFileSync('python3',['cost_analyzer.py',sample+'.rdw','--model',sample+'.json','--map',mapping,
      '--container-commands',sample+'.txt','--reductions',sample+'.csv','--derive-profiles','--monthly-container-peaks',
      '--out',zip],{cwd:project});
   const selected=(hour)=>execFileSync('python3',['-c',`
import json, sys
from zipfile import ZipFile
from monthly_container_peaks import csv_bytes
with ZipFile(sys.argv[1]) as z:
    report = json.loads(z.read("monthly-container-peaks.json"))
scope = next(s for s in report["scopes"] if s["product"] == sys.argv[2])
scope["occurrences"] = [o for o in scope["occurrences"] if o["hour"] == sys.argv[3]]
report["scopes"] = [scope]
sys.stdout.buffer.write(csv_bytes(report))
`,zip,product,hour],{cwd:project});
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
   const errors=[];
   page.on('pageerror',e=>errors.push(e.message));
   const download=async element=>(await Promise.all([page.waitForEvent('download'),element.click()]))[0];
   async function inspect(frame){
     await frame.getByRole('button',{name:'MLC Monthly Summary',exact:true}).click();
     await frame.locator('#containerPeakScope').selectOption(JSON.stringify([cpc,product]));
     assert.deepEqual(await frame.locator('#containerPeakHour option').evaluateAll(e=>e.map(o=>o.value)),[ten,eleven]);
     const panel=frame.locator('#monthlyContainerPeaks');
     assert.match(await panel.locator('#containerPeakCoverage').innerText(),/8 of 744 observed hours/);
     const a=panel.locator('#containerPeakLpars tbody tr').first();
     assert.deepEqual((await a.locator('td').allTextContents()).slice(2,4),['Whole-Site-A','Online, Central']);
     assert.equal((await a.locator('td').allTextContents())[8],'0');
     assert.match(await a.innerText(),/Partial/);
     assert.equal(await panel.locator('#containerPeakTenantsBox').isHidden(),true);
     for(const hour of [ten,eleven]){
       await frame.locator('#containerPeakHour').selectOption(hour);
       const file=await download(panel.getByRole('button',{name:'Export selected peak CSV',exact:true}));
       assert.equal(file.suggestedFilename(),prefix+'-2025-01.csv');
       assert.deepEqual(readFileSync(await file.path()),selected(hour));
     }
     const lpars=panel.locator('#containerPeakLpars tbody tr');
     assert.equal(await lpars.count(),2);
     assert.match(await lpars.last().innerText(),/0\.125.*0\.875/s);
     assert.deepEqual((await panel.locator('#containerPeakTenants tbody tr').first().locator('td').allTextContents()).slice(0,9),
        ['DEMOA2','Tenant-Site-B','—','POLICY','AUX','2025-01-10T09:00:00+00:00','Measured','80','12']);
   }
   await page.goto('http://127.0.0.1:'+port+'/SMF-Workbench.html');
   await page.locator('#files').setInputFiles(sample+'.rdw');
   await page.locator('#results').waitFor({state:'visible'});
   await page.locator('#advanced > summary').click();
   await page.locator('#model').setInputFiles(sample+'.json');
   const input=(name)=>page.locator('#full-form input[name="'+name+'"]');
   await input('mapping').setInputFiles(mapping);
   await input('container_commands').setInputFiles(sample+'.txt');
   await input('credits').setInputFiles(sample+'.csv');
   await input('derive_profiles').check();
   await input('monthly_container_peaks').check();
   await page.locator('#run-full').click();
   await page.locator('#full-links iframe[data-loaded="summary.html"]').waitFor({timeout:65000});
   await inspect(page.frameLocator('#full-links iframe'));
   const archive=await download(page.locator('#full-links a[download="report.zip"]'));
   for (const file of [prefix+'.json',prefix+'.csv','container-declarations.json','capacity.json'])
     assert.deepEqual(member(await archive.path(),file),member(zip,file));
   await input('monthly_container_peaks').uncheck();
   await page.locator('#run-full').click();
   await page.locator('#full-links iframe[data-loaded="summary.html"]').waitFor({timeout:65000});
   const original=page.frameLocator('#full-links iframe');
   await original.getByRole('button',{name:'MLC Monthly Summary',exact:true}).click();
   assert.equal(await original.locator('#monthlyContainerPeaks').count(),0);
   await page.goto('http://127.0.0.1:'+port+'/Start.html#monthly-container-summary',{waitUntil:'domcontentloaded'});
   await page.context().setOffline(true);
   await inspect(page.frameLocator('#monthly-container-summary'));
   assert.deepEqual(errors,[]);
   console.log('Hosted Workbench and offline Start show both tied peak scopes and export exact CLI rows.');
 } finally{
   await browser?.close();
   server?.kill();
   rmSync(root,{recursive:true,force:true});
 }
})().catch(error=>{console.error(error);process.exitCode=1;});
