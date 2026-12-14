/* Optional hosted and portable Chromium acceptance for historical P5 drill-down. */
const assert=require('node:assert/strict');
const {chromium}=require('playwright');
const {spawn,execFileSync}=require('node:child_process');
const fs=require('node:fs');
const os=require('node:os');
const {resolve}=require('node:path');
process.chdir(resolve(__dirname,'..'));

(async()=>{
 const root=fs.mkdtempSync(resolve(os.tmpdir(),'ca-peak-browser-'));
 let browser, server;
 try {
  execFileSync('python3',['examples/make_group_product_demo.py',root],
               {env:{...process.env,PYTHONDONTWRITEBYTECODE:'1'}});
  server=spawn('python3',['-m','http.server','0','--bind','127.0.0.1'],{env:{...process.env,PYTHONUNBUFFERED:'1'}});
  const port=await new Promise((resolve,reject)=>{
    const timeout=setTimeout(()=>reject(new Error('HTTP server did not start')),5000);
    server.stdout.on('data', buf=>{const match=String(buf).match(/port ([0-9]+)/);if(match){clearTimeout(timeout);resolve(match[1]);}});
    server.on('error',reject);
  });
  browser=await chromium.launch({executablePath:process.env.COST_ANALYZER_PEAK_CHROMIUM,
                                headless:true,args:['--no-proxy-server']});
  const page=await browser.newPage({acceptDownloads:true});
  page.on('pageerror',err=>console.error(err.message));
  const origin='http://127.0.0.1:'+port;
  const selector='#historical-peak-reference';
  async function useReport(input,model,reference,sourceKind,expectedGroup,delta) {
    await page.goto(origin+'/SMF-Workbench.html');
    await page.locator('#files').setInputFiles(input);
    await page.locator('#results').waitFor({state:'visible'});
    await page.locator('#advanced > summary').click();
    await page.locator('#model').setInputFiles(model);
    await page.locator('#full-form input[name="historical"]').check();
    if(reference)await page.locator('#full-form input[name="historical_peak_reference"]').setInputFiles(reference);
    await page.locator('#run-full').click();
    await page.locator('#full-links iframe[data-loaded="summary.html"]').waitFor({timeout:45000});
    const frame=page.frameLocator('#full-links iframe');
    const link='nav a[href="historical-caps.html"]';
    await frame.locator(link).click();
    await page.locator('#full-links iframe[data-loaded="historical-caps.html"]').waitFor();
    const panel=frame.locator(selector);
    assert.match(await panel.textContent(),expectedGroup);
    await panel.locator('a[href^="#product-"]').first().click();
    const focused=frame.locator('tr:focus');
    assert.match(await focused.getAttribute('id'),/^product-\d+-hour-1$/);
    await panel.locator('a[href^="#writer-"]').first().click();
    assert.match(await frame.locator('tr:focus').getAttribute('id'),/^writer-\d+-hour-1$/);
    const waiting=page.waitForEvent('download');
    await page.locator('#full-links a[download="report.zip"]').click();
    const download=await waiting;
    const json=JSON.parse(execFileSync('unzip',['-p',await download.path(),'historical-peak-comparison.json'],{encoding:'utf8'}));
    assert.equal(json.source.kind,sourceKind);
    assert.equal(json.totals.reference_minus_group_msu,delta);
  }
  await useReport(resolve(root,'synthetic-group-p5.rdw'),resolve(root,'synthetic-group-p5-model.json'),
                  resolve('examples/scrt-figure277-db2-reference.json'),
                  'published_example',/72 MSU from LPAR2, LPAR3 versus 70 MSU \(binding\)/,'0');
  await page.goto(origin+'/Start.html#gcap-historical-caps');
  const demo=page.frameLocator('#gcap-historical-caps').locator(selector);
  assert.match(await demo.textContent(),/72 MSU from LPAR2, LPAR3 versus 70 MSU \(binding\)/);
  const offline=page.frameLocator('#gcap-historical-caps');
  const stages=offline.locator('.peak-stages').filter({hasText:'How Db2 reached its peak'});
  await stages.locator('summary').click();
  const hours=stages.locator('.peak-calculation');
  assert.equal(await hours.count(),2);
  for(const [index,expected] of [
    [['LPAR2','32','Defined capacity · 28','Binding','4','28','LGRPA','0'],
     ['LPAR3','45','Defined capacity · 44','Binding','1','44','LGRPA','0'],
     ['LGRPA','28 + 44','72','70','Binding · group only','2','70']],
    [['LPAR2','26','Defined capacity · 28','Nonbinding','0','26','LGRPA','26'],
     ['LPAR3','44','Defined capacity · 44','Nonbinding','0','44','LGRPA','44'],
     ['LGRPA','26 + 44','70','70','Nonbinding · retained by LPARs','0','0']]
  ].entries()){
    const hour=hours.nth(index);
    assert.deepEqual(await hour.locator('tbody tr').evaluateAll(rows=>
      rows.map(row=>Array.from(row.cells,cell=>cell.textContent))),expected);
    await hour.locator('h4 a').click();
    assert.equal(await offline.locator('tr:focus').getAttribute('id'),'product-0-hour-'+(index+1));
    await hour.getByRole('link',{name:'LPAR3'}).click();
    assert.equal(await offline.locator('tr:focus').getAttribute('id'),'writer-2-hour-'+(index+1));
  }
  console.log('Hosted published P5 drill-down, ZIP evidence, and portable binding demo all passed.');
 }finally{await browser?.close();server?.kill();fs.rmSync(root,{recursive:true,force:true});}
})().catch(err=>{console.error(err);process.exitCode=1;});
