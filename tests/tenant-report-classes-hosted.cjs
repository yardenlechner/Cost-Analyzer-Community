/* Optional hosted and portable Tenant Report Class navigation and real download check. */
const assert=require('node:assert/strict');
const {chromium}=require('playwright');
const {spawn,execFileSync}=require('node:child_process');
const fs=require('node:fs');
const os=require('node:os');
const {join,resolve}=require('node:path');
const project=resolve(__dirname,'..');
const example=name=>join(project,'examples','tenant-report-classes'+name);
const zipped=(path,name)=>execFileSync('python3',['-c',
 'import sys,zipfile; sys.stdout.buffer.write(zipfile.ZipFile(sys.argv[1]).read(sys.argv[2]))',path,name]);

(async()=>{
 const tmp=fs.mkdtempSync(join(os.tmpdir(),'ca-tenant-hosted-'));
 const server=spawn('python3',['-m','http.server','0','--bind','127.0.0.1'],{
   cwd:project,env:{...process.env,PYTHONUNBUFFERED:'1'},stdio:['ignore','pipe','ignore']});
 let browser;
 try {
  const port=await new Promise((accept,reject)=>{
   const deadline=setTimeout(()=>reject(Error('Local HTTP server did not start')),5000);
   server.on('error',reject);
   server.stdout.on('data',chunk=>{const match=String(chunk).match(/port (\d+)/);if(match){clearTimeout(deadline);accept(match[1])}});
  });
  const input=example('.rdw'), model=example('-model.json'), map=example('-map.csv');
  const hour='2025-01-10T14:00:00', normal=join(tmp,'normal.zip');
  execFileSync('python3',['cost_analyzer.py',input,'--model',model,'--map',map,'--derive-profiles','--peak-jobs',
    '--tenant-report-classes','--job-hour',hour,'--out',normal],{cwd:project});
  const selected=JSON.parse(zipped(normal,'product-job-windows.json')).find(row=>row.product==='DEMO <REGISTERED>');
  const later=selected.interval_windows.find(w=>w.hour===hour);
  const csv=JSON.parse(zipped(normal,selected.json)).tenant_report_classes.export;
  browser=await chromium.launch({executablePath:process.env.COST_ANALYZER_TENANT_CHROMIUM,headless:true,args:['--no-proxy-server']});
  const page=await browser.newPage({acceptDownloads:true});
  const origin='http://127.0.0.1:'+port;
  await page.goto(origin+'/SMF-Workbench.html');
  await page.locator('#files').setInputFiles(input);
  await page.locator('#results').waitFor({state:'visible'});
  await page.locator('#advanced > summary').click();
  await page.locator('#model').setInputFiles(model);
  await page.locator('#full-form input[name="mapping"]').setInputFiles(map);
  for(const flag of ['derive_profiles','job_windows','tenant_report_classes']){
   await page.locator(`#full-form input[name="${flag}"]`).check();
  }
  await page.locator('#job-hours').fill(hour);
  await page.locator('#run-full').click();
  await page.locator('#full-links iframe[data-loaded="summary.html"]').waitFor({timeout:45000});
  const host=page.frameLocator('#full-links iframe');
  await host.locator(`a[href="${selected.html}"]`).first().click();
  await page.locator(`#full-links iframe[data-loaded="${selected.html}"]`).waitFor();
  async function download(anchor){
   const waiting=page.waitForEvent('download',{timeout:8000});
   await anchor.click();return await waiting;
  }
  async function verify(frame){
   await frame.locator('a[href="#tenant-report-classes"]').click();
   assert.equal(await frame.locator(':focus').getAttribute('id'),'tenant-report-classes');
   const button=frame.locator('#tenant-csv');
   const all=await download(button);
   assert.equal(all.suggestedFilename(),csv);
   assert.deepEqual(fs.readFileSync(await all.path()),zipped(normal,csv));
   await frame.locator('#product-ranking input[value="DEMOA2"]').uncheck();
   await frame.locator('#tenant-class').selectOption('AUX');
   assert.equal(await frame.locator('#tenant-row-count').textContent(),'Showing 4 evidence rows.');
   const filtered=await download(button);
   const bytes=fs.readFileSync(await filtered.path()).toString('utf8');
   assert.match(bytes,/"DEMOA1"/);
   assert.doesNotMatch(bytes,/"DEMOA2"/);
  }
  await verify(host);
  await host.locator(`#job-intervals a[href="${later.html}"]`).click();
  await page.locator(`#full-links iframe[data-loaded="${later.html}"]`).waitFor();
  assert.deepEqual(await host.locator('#product-ranking input:checked').evaluateAll(rows=>rows.map(input=>input.value)),['DEMOA2']);
  const archive=await download(page.locator('#full-links a[download="report.zip"]'));
  for(const member of [selected.json,later.json,csv,'gp-control.json']){
   assert.deepEqual(zipped(await archive.path(),member),zipped(normal,member));
  }
  const id='tenant-'+selected.html.replace(/\.html$/,'');
  await page.goto(origin+'/Start.html#'+id);
  const portable=page.frameLocator('#'+id);
  await verify(portable);
  const portableLater='tenant-'+later.html.replace(/\.html$/,'');
  await portable.locator(`#job-intervals a[href="#${portableLater}"]`).click();
  await page.frameLocator('#'+portableLater).locator('#tenant-report-classes').waitFor({state:'visible'});
  console.log('Hosted and offline product links, anchor focus, interval changes, and real scoped CSV downloads passed.');
 }finally{
  await browser?.close();server.kill();fs.rmSync(tmp,{recursive:true,force:true});
 }
})().catch(error=>{console.error(error);process.exitCode=1});
