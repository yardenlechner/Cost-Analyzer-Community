/* Optional end-to-end contract charts, focus and real CSV using Playwright and Chromium. */
const assert=require('node:assert/strict');
const {chromium}=require('playwright');
const {spawn,execFileSync}=require('node:child_process');
const fs=require('node:fs');
const os=require('node:os');
const {resolve}=require('node:path');
process.chdir(resolve(__dirname,'..'));

(async()=>{
 const root=fs.mkdtempSync(resolve(os.tmpdir(),'ca-contract-browser-'));
 let browser, server;
 try {
  const budget=resolve(root,'budget.csv');
  fs.writeFileSync(budget,fs.readFileSync('examples/demo-budget.csv','utf8')
    .replace('2025-03,75,75,,110','2025-03,75,49.75,,110').replace('2025-06,75,,80,','2025-06,75,,,'));
  server=spawn('python3',['-m','http.server','0','--bind','127.0.0.1'],{env:{...process.env,PYTHONUNBUFFERED:'1'}});
  const port=await new Promise((resolve,reject)=>{
    const timeout=setTimeout(()=>reject(new Error('HTTP test server did not start')),5000);
    server.stdout.on('data', buf=>{const match=String(buf).match(/port ([0-9]+)/);if(match){clearTimeout(timeout);resolve(match[1]);}});
    server.on('error',reject);
  });
  browser=await chromium.launch({executablePath:process.env.COST_ANALYZER_CONTRACT_CHROMIUM,
                                headless:true,args:['--no-proxy-server']});
  const page=await browser.newPage({acceptDownloads:true});
  page.on('pageerror',err=>console.error(err.message));
  const origin='http://127.0.0.1:'+port;
  await page.goto(origin+'/SMF-Workbench.html');
  await page.locator('#files').setInputFiles(resolve('examples/gp-control.rdw'));
  await page.locator('#results').waitFor({state:'visible'});
  await page.locator('#advanced > summary').click();
  await page.locator('#model').setInputFiles(resolve('examples/committee-model.json'));
  await page.locator('#full-form input[name="mapping"]').setInputFiles(resolve('examples/committee-job-map.csv'));
  await page.locator('#full-form input[name="contract_config"]').setInputFiles(resolve('examples/demo-contract.json'));
  await page.locator('#full-form input[name="budget"]').setInputFiles(budget);
  await page.locator('#run-full').click();
  await page.waitForFunction(()=>document.querySelector('#full-status').textContent.includes('enable --show-prices'));
  assert.equal(await page.locator('#full-links').isHidden(),true);
  await page.locator('#full-form input[name="show_prices"]').check();
  await page.locator('#run-full').click();
  await page.locator('#full-links iframe[data-loaded="summary.html"]').waitFor({timeout:45000});
  const report=page.frameLocator('#full-links iframe');
  await report.locator('a[href="contract.html"]').click();
  await page.locator('#full-links iframe[data-loaded="contract.html"]').waitFor();

  async function selectMonth(frame) {
    await frame.locator('#to-date-button').click();
    await frame.locator('#to-date-chart a[href="#billing-2025-04"] text').click();
    assert.equal(await frame.locator('tr:focus').getAttribute('id'),'billing-2025-04');
    assert.equal(await frame.locator('tr.billing-selected').getAttribute('id'),'billing-2025-04');
    assert.equal(await frame.locator('#monthly-chart').isHidden(),true);
    assert.equal(await frame.locator('#to-date-button').getAttribute('aria-pressed'),'true');
    await frame.locator('a[href="#variance-table"]').click();
    assert.equal(await frame.locator('h2:focus').getAttribute('id'),'variance-table');
  }
  await selectMonth(report);
  assert.equal(await report.locator('#discount-controls').count(),0);
  assert.match(await report.locator('#forecast-discount + p').innerText(),/Missing charges for 2025-06/);
  assert.match(await report.locator('#forecast-reduction + p').innerText(),/Annual target unavailable.*2025-06/);
  assert.equal(await report.locator('#forecast-reduction + p strong').count(),0);
  assert.deepEqual(await report.locator('#billing-2025-06 td').allTextContents(),
                   ['75','—','—','Unknown','—','450','—','—','Unknown','2025-06']);
  assert.deepEqual(await report.locator('#billing-2025-07 td').allTextContents(),
                   ['75','—','80','Projected','+5','525','—','—','Unknown','2025-06']);

  async function download(frame) {
    const waiting=page.waitForEvent('download',{timeout:8000});
    await frame.locator('a[download="contract-variance.csv"]').click();
    const result=await waiting;
    assert.equal(result.suggestedFilename(),'contract-variance.csv');
    const bytes=fs.readFileSync(await result.path());
    assert.deepEqual([...bytes.subarray(0,3)],[0xef,0xbb,0xbf]);
    return bytes;
  }
  const hostedBytes=await download(report);
  const hosted=hostedBytes.toString('utf8').split('\r\n');
  assert.equal(hosted[3],'2025-03,DEMO,75,49.75,,49.75,actual,-25.25,225,199.75,-25.25,actual,');
  assert.equal(hosted[6],'2025-06,DEMO,75,,,,unknown,,450,,,unknown,2025-06');
  assert.equal(hosted[7],'2025-07,DEMO,75,,80,80,projected,5,525,,,unknown,2025-06');
  const zip=page.waitForEvent('download',{timeout:8000});
  await page.locator('#full-links a[download="report.zip"]').click();
  assert.deepEqual(execFileSync('unzip',['-p',await (await zip).path(),'contract-variance.csv']),hostedBytes);

  async function checkDiscount(frame) {
    const start=frame.locator('#discount-start'), end=frame.locator('#discount-end');
    const rate=frame.locator('#discount-rate'), result=frame.locator('#discount-result');
    const monthly=result.locator('tbody tr');
    const totals=()=>result.locator('tfoot td').allTextContents();
    assert.equal(await result.isHidden(),true);
    await start.selectOption('2025-07');
    await rate.fill('10');
    assert.equal(await result.isVisible(),true);
    for(let i=0;i<12;i++){
      assert.deepEqual(await monthly.nth(i).locator('td').allTextContents(),
        i<3?['Actual','75','75']:['Projected','80',i<6?'80':'72']);
    }
    assert.deepEqual(await totals(),['945','897','+45','-3']);
    assert.match(await frame.locator('#discount-status').innerText(),/3 under budget/);
    assert.equal(await frame.locator('#billing-2025-12 td').nth(2).innerText(),'80');
    await end.selectOption('2025-07');
    await rate.fill('0.000000000001');
    assert.deepEqual(await totals(),['945','944.9999999999992','+45','+44.9999999999992']);
    await end.selectOption('2025-06');
    assert.equal(await result.isHidden(),true);
    await start.selectOption('2025-01');
    await rate.fill('100');
    assert.deepEqual(await totals(),['945','705','+45','-195']);
    assert.deepEqual(await monthly.first().locator('td').allTextContents(),['Actual','75','75']);
    await rate.fill('0');
    assert.deepEqual(await totals(),['945','945','+45','+45']);
    for(const invalid of ['100.000000000001','-1','1e2','']){
      await rate.fill(invalid);
      assert.equal(await result.isHidden(),true);
    }
    await rate.fill('15');
    await end.selectOption('2025-03');
    assert.equal(await result.isHidden(),true);
    await frame.locator('#discount-reset').click();
    assert.equal(await rate.inputValue(),'');
    assert.equal(await end.inputValue(),'2025-12');
    await start.selectOption('2025-07');
    await rate.fill('10');
  }

  async function checkTarget(frame, amounts, remaining, budget) {
    const target=frame.locator('#forecast-reduction + p');
    await target.waitFor();
    assert.deepEqual(await target.locator('strong').allTextContents(),amounts);
    const basis=await frame.locator('#forecast-reduction + p + p').innerText();
    assert.ok(basis.includes('Annual budget of '+budget+' less fixed actual charges of 225 leaves '+remaining));
    assert.ok(basis.includes('forecast of 720 across 9 projected months'));
    assert.deepEqual((await frame.locator('#billing-2025-03 td').allTextContents()).slice(1,4),['75','—','Actual']);
  }
  await page.locator('#full-form input[name="budget"]').setInputFiles(resolve('examples/demo-budget.csv'));
  await page.locator('#run-full').click();
  await page.locator('#full-links iframe[data-loaded="summary.html"]').waitFor({timeout:45000});
  await report.locator('a[href="contract.html"]').click();
  await checkTarget(report,['45 DEMO','6.25%'],'675','900');
  await checkDiscount(report);
  await page.goto(origin+'/Start.html#contract-events-contract');
  await checkTarget(page.frameLocator('#contract-events-contract'),['51.00 DEMO','7.09%'],'669.00','894.00');
  const revised=page.frameLocator('#contract-events-contract');
  await revised.locator('#discount-start').selectOption('2025-07');
  await revised.locator('#discount-rate').fill('10');
  assert.deepEqual(await revised.locator('#discount-result tfoot td').allTextContents(),['945','897','+51.00','+3']);
  await page.goto(origin+'/Start.html#one-contract');
  const portable=page.frameLocator('#one-contract');
  await selectMonth(portable);
  await checkTarget(portable,['45 DEMO','6.25%'],'675','900');
  await checkDiscount(portable);
  const sample=(await download(portable)).toString('utf8').split('\r\n');
  assert.equal(sample[4],'2025-04,DEMO,75,,80,80,projected,5,300,305,5,projected,');
  assert.equal(sample[12],'2025-12,DEMO,75,,80,80,projected,5,900,945,45,projected,');
  console.log('Hosted price gate, actual CSV and ZIP bytes, hashed month focus, and portable demo all passed.');
 }finally{await browser?.close();server?.kill();fs.rmSync(root,{recursive:true,force:true});}
})().catch(err=>{console.error(err);process.exitCode=1;});
