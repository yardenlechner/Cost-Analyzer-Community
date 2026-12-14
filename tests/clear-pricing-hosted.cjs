/* Run the packaged Full analysis form with a clear request and read priced and masked output. */
const assert=require('node:assert/strict');
const {execFileSync,spawn}=require('node:child_process');
const {mkdtempSync,readFileSync,rmSync}=require('node:fs');
const {tmpdir}=require('node:os');
const {join,resolve}=require('node:path');
const {chromium}=require('playwright');

(async()=>{
  const project=resolve(__dirname,'..');
  const temp=mkdtempSync(join(tmpdir(),'ca-clear-pricing-'));
  const assets=name=>join(project,'examples',name);
  const env={...process.env,PYTHONDONTWRITEBYTECODE:'1',PYTHONUNBUFFERED:'1'};
  let server,browser;
  try{
    execFileSync('python3',['examples/make_base_tier_pricing_demo.py',temp],{cwd:project,env});
    server=spawn('python3',['-m','http.server','0','--bind','127.0.0.1'],{cwd:project,env});
    const port=await new Promise((ok,fail)=>{
      const timeout=setTimeout(()=>fail(new Error('Local server did not start')),8000);
      server.on('error',fail);
      server.stdout.on('data',chunk=>{
        const match=String(chunk).match(/port ([0-9]+)/);
        if(match){clearTimeout(timeout);ok(match[1]);}
      });
    });
    browser=await chromium.launch({executablePath:process.env.COST_ANALYZER_CLEAR_CHROMIUM,
      headless:true,args:['--no-sandbox','--no-proxy-server']});
    const page=await browser.newPage({acceptDownloads:true});
    await page.goto('http://127.0.0.1:'+port+'/SMF-Workbench.html');
    await page.locator('#files').setInputFiles(join(temp,'base-tier-monthly.rdw'));
    await page.locator('#results').waitFor();
    await page.locator('#advanced > summary').click();
    const input=name=>page.locator(`#full-form input[name="${name}"]`);
    await input('model').setInputFiles(join(temp,'base-tier-monthly-model.json'));
    await input('mapping').setInputFiles(assets('synthetic70-map.csv'));
    await input('activity').setInputFiles(join(temp,'base-tier-activity.csv'));
    await input('cost_coefficient_adjustment').setInputFiles(assets('clear-pricing-monthly.json'));
    const frame=page.frameLocator('#full-links iframe');
    const monthly=()=>frame.locator('[data-view="monthly"]').click();
    const clear=frame.getByRole('link',{name:'Clear scenario pricing metrics'});
    const run=async()=>{
      await page.locator('#run-full').click();
      await page.locator('#full-links iframe[data-loaded="summary.html"]').waitFor({timeout:65000});
    };
    await input('show_prices').check();
    await run();
    await monthly();
    const rows=frame.locator('#monthReport tbody tr');
    const product=name=>rows.filter({has:frame.getByRole('cell',{name,exact:true})}).first();
    assert.match(await product('AT-TIER').textContent(),/Remaining named tier ratesFixed base cleared; Active/);
    assert.match(await product('ABOVE-TIER').textContent(),/No usable tariff in selected tableMetric cleared; charge withheld/);
    assert.equal(await product('AT-TIER').locator('td').nth(8).textContent(),'20');
    assert.equal(await product('ABOVE-TIER').locator('td').nth(8).textContent(),'—');
    await clear.click();
    await frame.getByRole('heading',{name:'Clear scenario pricing metrics'}).waitFor();
    const outcomes=frame.getByRole('table',{name:'Pricing basis after clear'});
    assert.match(await outcomes.locator('tbody').textContent(),/AT-TIERSite scenarioRemaining named tier rates/);
    const pending=page.waitForEvent('download');
    await frame.getByRole('link',{name:'Download adjusted model'}).click();
    const output=JSON.parse(readFileSync(await (await pending).path()));
    assert.equal(output.evaluation_cost_tables['Site scenario']['AT-TIER'].base_if_active,null);
    assert.equal(output.evaluation_cost_tables['Site scenario']['ABOVE-TIER'].bands[1].rate,null);
    assert.equal(output.evaluation_cost_tables['Site renewal']['AT-TIER'].base_if_active,'110');
    await input('show_prices').uncheck();
    await run();
    assert.equal(await clear.count(),0);
    await monthly();
    await frame.getByRole('columnheader',{name:'Scope'}).waitFor();
    assert.equal(await frame.getByRole('columnheader',{name:/Scenario charge|Tariff status/}).count(),0);
    console.log('Hosted clear, withheld charges, saved model and price mask passed.');
  }finally{
    await browser?.close();
    server?.kill();
    rmSync(temp,{recursive:true,force:true});
  }
})().catch(error=>{console.error(error);process.exitCode=1;});
