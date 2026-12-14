/* Normal hosted Pyodide upload and offline evidence agree with ordinary CLI exports. */
const assert=require('node:assert/strict');
const {spawn,execFileSync}=require('node:child_process');
const {mkdtempSync,readFileSync,rmSync}=require('node:fs');
const {join,resolve}=require('node:path');
const {tmpdir}=require('node:os');
const {chromium}=require('playwright');
const project=resolve(__dirname,'..'), name='monthly-container-activity-max';
const member=(zip,file)=>execFileSync('unzip',['-p',zip,file],{maxBuffer:16*1024*1024});
const portableHash='monthly-container-'+name;

(async()=>{
 const tmp=mkdtempSync(join(tmpdir(),'ca-container-activity-browser-')), cli=join(tmp,'cli.zip');
 let browser,server;
 try{
   execFileSync('python3',['examples/make_monthly_container_activity_demo.py',tmp],{cwd:project});
   const file=(suffix)=>join(tmp,'container-'+suffix);
   execFileSync('python3',['cost_analyzer.py',file('capture.rdw'),'--model',file('model.json'),'--map',file('map.csv'),
    '--activity',file('product.csv'),'--container-commands',file('declarations.txt'),'--reductions',file('reductions.csv'),
    '--container-activity-r4ha',file('activity-r4ha.csv'),'--out',cli],{cwd:project});
   const selected=(hour)=>execFileSync('python3',['-c',`
import json, sys
from zipfile import ZipFile
from monthly_container_activity import csv_bytes
with ZipFile(sys.argv[1]) as zipped:
    r=json.loads(zipped.read("monthly-container-activity-max.json"))
r["rows"]=[a for a in r["rows"] if a["cpc"]=="CPC-A" and a["usage_month"]=="2024-01"]
r["peak_scopes"]=[s for s in r["peak_scopes"] if (s["usage_month"],s["cpc"],s["product"]) ==
    ("2024-01","CPC-A","DEMO-PRODUCT")]
for s in r["peak_scopes"]:
    s["occurrences"]=[o for o in s["occurrences"] if o["hour"]==sys.argv[2]]
sys.stdout.buffer.write(csv_bytes(r))
`,cli,hour],{cwd:project});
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
   const page=await browser.newPage({acceptDownloads:true});
   const errors=[];
   page.on('pageerror',e=>errors.push(e.message));
   const download=async el=>(await Promise.all([page.waitForEvent('download'),el.click()]))[0];
   const report='#full-links iframe', frame=page.frameLocator(report);
   await page.goto(origin+'/SMF-Workbench.html',{waitUntil:'domcontentloaded'});
   await page.locator('#files').setInputFiles(file('capture.rdw'));
   await page.locator('#results').waitFor({state:'visible'});
   await page.locator('#advanced > summary').click();
   const input=(s)=>page.locator('#full-form input[name="'+s+'"]');
   for(const [field,suffix] of Object.entries({model:'model.json',mapping:'map.csv',activity:'product.csv',
       container_commands:'declarations.txt',credits:'reductions.csv',container_activity_r4ha:'activity-r4ha.csv'}))
     await input(field).setInputFiles(file(suffix));
   async function run(){
     await page.locator('#run-full').click();
     await page.locator(report+'[data-loaded="summary.html"]').waitFor({timeout:65000});
     await frame.getByRole('link',{name:/Monthly Container activity MAX/}).click();
     await frame.locator('#activity-maxima tbody tr').first().waitFor();
   }
   await run();
   assert.match(await frame.locator('#activity-period').innerText(),/billing 2024-04/);
   assert.match(await frame.locator('#activity-maxima tbody').innerText(),/123\.00000000000000000007/);
   assert.equal(await frame.locator('#activity-maxima tbody td').nth(2).innerText(),'Online, Central');
   await frame.locator('#activity-product').selectOption(JSON.stringify('DEMO-PRODUCT'));
   for(const [hour,reduction] of [['2024-01-02T15:00:00','1.25'],['2024-01-02T16:00:00','3.5']]){
     await frame.locator('#activity-tie').selectOption(hour);
     await frame.locator('#activity-lpar').selectOption('SHARED');
     assert.equal(await frame.locator('#activity-reductions tbody td').nth(3).innerText(),reduction);
     assert.equal(await frame.locator('#activity-maxima tbody td').nth(10).innerText(),'123.00000000000000000007');
     assert.deepEqual(readFileSync(await (await download(frame.locator('#activity-csv'))).path()),selected(hour));
   }
   await frame.locator('#activity-cpc').selectOption('CPC-B');
   assert.equal(await frame.locator('#activity-maxima tbody td').nth(10).innerText(),'0');
   await frame.locator('#activity-month').selectOption('2024-02');
   assert.equal(await frame.locator('#activity-maxima tbody td').nth(10).innerText(),'—');
   const source=await download(frame.getByRole('link',{name:'Download original activity input'}));
   const audit=await download(frame.getByRole('link',{name:'Download complete audit JSON'}));
   const csv=await download(frame.getByRole('link',{name:'Download all archive CSV rows'}));
   assert.deepEqual(readFileSync(await source.path()),member(cli,'container-activity-input.csv'));
   assert.deepEqual(readFileSync(await audit.path()),member(cli,name+'.json'));
   assert.deepEqual(readFileSync(await csv.path()),member(cli,name+'.csv'));
   await input('container_activity_r4ha').setInputFiles(await source.path());
   await run();
   const archive=await download(page.locator('#full-links a[download="report.zip"]'));
   assert.deepEqual(member(await archive.path(),name+'.json'), member(cli,name+'.json'));
   await page.goto(origin+'/Start.html#'+portableHash,{waitUntil:'domcontentloaded'});
   await page.context().setOffline(true);
   const offline=page.frameLocator('#'+portableHash);
   await offline.locator('#activity-maxima tbody tr').first().waitFor();
   assert.match(await offline.locator('#activity-maxima tbody').innerText(),/38\.125/);
   assert.equal(await offline.locator('#activity-maxima tbody td').nth(2).innerText(),'Online, Central');
   await offline.locator('#activity-product').selectOption(JSON.stringify('DEMO <REGISTERED>'));
   assert.deepEqual(await offline.locator('#activity-tie option').evaluateAll(os=>os.map(o=>o.value)),
                    ['2025-01-10T10:00:00','2025-01-10T11:00:00']);
   await offline.locator('#activity-tie').selectOption('2025-01-10T10:00:00');
   assert.deepEqual(await offline.locator('#activity-maxima tbody tr td:first-child').allTextContents(),['DEMOA1']);
   assert.equal(await offline.locator('#activity-reductions tbody td').nth(3).innerText(),'0');
   await offline.locator('#activity-tie').selectOption('2025-01-10T11:00:00');
   assert.deepEqual(await offline.locator('#activity-maxima tbody tr td:first-child').allTextContents(),['DEMOA1','DEMOA2']);
   assert.match(await offline.locator('#activity-reductions tbody').innerText(),/0\.125/);
   const offlineSource=await download(offline.getByRole('link',{name:'Download original activity input'}));
   assert.match(readFileSync(await offlineSource.path(),'utf8'),/,38\.125$/m);
   await offline.getByRole('link',{name:'Capacity report',exact:true}).click();
   await page.frameLocator('#monthly-container-summary').getByRole('button',{name:'MLC Monthly Summary',exact:true}).waitFor();
   assert.deepEqual(errors,[]);
   console.log('Real hosted replay, filtered downloads and shared portable Container MAX evidence agree with normal inputs.');
 }finally{
   await browser?.close(); server?.kill(); rmSync(tmp,{recursive:true,force:true});
 }
})().catch(error=>{console.error(error);process.exitCode=1;});
