/* Genuine local browser upload, coefficient downloads and reanalysis, and offline demo. */
const assert = require('node:assert/strict');
const {execFileSync, spawn} = require('node:child_process');
const {mkdtempSync, readFileSync, rmSync} = require('node:fs');
const {tmpdir} = require('node:os');
const {join, resolve} = require('node:path');
const {chromium} = require('playwright');

const project = resolve(__dirname, '..');
const fixture = name => join(project, 'examples', name);
const replay = 'cost-coefficients-input.json';
const model = 'adjusted-cost-model.json';
const audit = 'cost-coefficients.json';
const member = (zip, name) => execFileSync('unzip', ['-p', zip, name], {maxBuffer:32*1024*1024});

async function download(page, button, name) {
  const pending = page.waitForEvent('download', {timeout:12000});
  await button.click();
  const file = await pending;
  assert.equal(file.suggestedFilename(), name);
  return file.path();
}

async function reportFiles(page, frame, expected) {
  await frame.getByRole('heading',{name:'Scenario cost coefficient adjustment',exact:true}).waitFor();
  for (const name of [model,replay]) {
    const path = await download(page,frame.locator(`a[download="${name}"]`),name);
    assert.deepEqual(readFileSync(path),expected[name]);
  }
}

(async()=>{
  const scratch = mkdtempSync(join(tmpdir(),'ca-coefficient-hosted-'));
  const local = name => join(scratch,name);
  const env = {...process.env,PYTHONDONTWRITEBYTECODE:'1'};
  const python = args => execFileSync('python3',args,{cwd:project,env});
  let server, browser;
  try {
    python(['examples/make_base_tier_pricing_demo.py',scratch]);
    const cli = local('cli.zip');
    const monthlyInput = fixture('cost-coefficients-monthly.json');
    python(['cost_analyzer.py',local('base-tier-monthly.rdw'),'--model',local('base-tier-monthly-model.json'),
      '--map',fixture('synthetic70-map.csv'),'--activity',local('base-tier-activity.csv'),'--show-prices',
      '--adjust-cost-coefficients',monthlyInput,'--out',cli]);
    const assets = Object.fromEntries([model,replay,audit].map(name=>[name,member(cli,name)]));
    const planZip = local('plan.zip');
    python(['cost_analyzer.py',fixture('gp-control.rdw'),'--model',local('base-tier-planning-model.json'),
      '--map',fixture('committee-job-map.csv'),'--show-prices','--derive-profiles','--adjust-cost-coefficients',
      fixture('cost-coefficients-planning.json'),'--out',planZip]);
    server = spawn('python3',['-m','http.server','0','--bind','127.0.0.1'],{cwd:project,env:{...env,PYTHONUNBUFFERED:'1'}});
    const port = await new Promise((resolve,reject)=>{
      const timeout=setTimeout(()=>reject(new Error('HTTP server did not start')),8000);
      server.stdout.on('data',chunk=>{
        const match=String(chunk).match(/port ([0-9]+)/);
        if (match){clearTimeout(timeout);resolve(match[1]);}
      });
      server.on('error',reject);
    });
    browser=await chromium.launch({executablePath:process.env.COST_ANALYZER_COEFFICIENT_CHROMIUM,
      headless:true,args:['--no-sandbox','--no-proxy-server']});
    const context=await browser.newContext({acceptDownloads:true});
    const page=await context.newPage();
    await page.goto('http://127.0.0.1:'+port+'/SMF-Workbench.html');
    await page.locator('#files').setInputFiles(local('base-tier-monthly.rdw'));
    await page.locator('#results').waitFor({state:'visible'});
    await page.locator('#advanced > summary').click();
    const input=name=>page.locator(`#full-form input[name="${name}"]`);
    await input('model').setInputFiles(local('base-tier-monthly-model.json'));
    await input('mapping').setInputFiles(fixture('synthetic70-map.csv'));
    await input('activity').setInputFiles(local('base-tier-activity.csv'));
    await input('cost_coefficient_adjustment').setInputFiles(monthlyInput);
    await input('show_prices').check();
    const frame=page.frameLocator('#full-links iframe');
    async function run(){
      await page.locator('#run-full').click();
      await page.locator('#full-links iframe[data-loaded="summary.html"]').waitFor({timeout:65000});
    }
    async function monthlyCsv(){
      await frame.locator('[data-view="monthly"]').click();
      const rows=frame.locator('#monthReport tbody tr');
      assert.match(await rows.filter({has:frame.getByRole('cell',{name:'ABOVE-TIER',exact:true})}).first().textContent(),/123\.375/);
      return readFileSync(await download(page,frame.locator('#monthCsv'),'mlc-summary-2024-01.csv'));
    }
    await run();
    await frame.getByRole('link',{name:/Scenario cost coefficient adjustment/}).click();
    await page.locator('#full-links iframe[data-loaded="cost-coefficients.html"]').waitFor();
    const data = await frame.getByRole('table',{name:'Selected coefficients'}).locator('tbody tr').allTextContents();
    assert.match(data[0],/3\.375/);
    await reportFiles(page,frame,assets);
    await frame.getByRole('link',{name:'Capacity report'}).click();
    await page.locator('#full-links iframe[data-loaded="summary.html"]').waitFor();
    const changed = await monthlyCsv();
    const originalZip=await download(page,page.locator('#full-links a[download="report.zip"]'),'report.zip');
    for(const name of [model,replay,audit,'capacity.json'])assert.deepEqual(member(originalZip,name),member(cli,name));

    await input('model').setInputFiles({name:model,mimeType:'application/json',buffer:assets[model]});
    await input('cost_coefficient_adjustment').setInputFiles([]);
    await run();
    assert.equal(await frame.getByRole('link',{name:/Scenario cost coefficient adjustment/}).count(),0);
    assert.deepEqual(await monthlyCsv(),changed);

    await input('model').setInputFiles(local('base-tier-monthly-model.json'));
    await input('cost_coefficient_adjustment').setInputFiles(monthlyInput);
    await input('show_prices').uncheck();
    await run();
    assert.equal(await frame.getByRole('link',{name:/Scenario cost coefficient adjustment/}).count(),0);
    await frame.locator('[data-view="monthly"]').click();
    assert.equal(await frame.getByRole('columnheader',{name:/Scenario charge/}).count(),0);

    await context.setOffline(true);
    const offline=await context.newPage();
    await offline.setContent(readFileSync(join(project,'Start.html'),'utf8'));
    await offline.locator('nav a[href="#cost-coefficients-cost-coefficients"]').click();
    await reportFiles(offline,offline.frameLocator('#cost-coefficients-cost-coefficients'),
      Object.fromEntries([model,replay].map(name=>[name,member(planZip,name)])));
    await offline.locator('nav a[href="#cost-coefficients-planning"]').click();
    const planned=offline.frameLocator('#cost-coefficients-planning').locator('#policy-money tr').filter({hasText:'DEMO-REGISTERED'});
    assert.match(await planned.first().textContent(),/368\.75 DEMO/);
    console.log('Hosted edit, scoped prices, model and request downloads, model-alone replay, price gating and offline planning passed.');
  } finally {
    await browser?.close();
    server?.kill();
    rmSync(scratch,{recursive:true,force:true});
  }
})().catch(error=>{console.error(error);process.exitCode=1;});
