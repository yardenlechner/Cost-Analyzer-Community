/* Local Workbench upload, monthly prices and copy replays through actual Chromium. */
const assert = require('node:assert/strict');
const {execFileSync, spawn} = require('node:child_process');
const {mkdtempSync, readFileSync, rmSync} = require('node:fs');
const {tmpdir} = require('node:os');
const {join, resolve} = require('node:path');
const {chromium} = require('playwright');

const project = resolve(__dirname, '..');
const fixture = name => join(project, 'examples', name);
const replay = 'cost-coefficients-input.json', model = 'adjusted-cost-model.json', audit = 'cost-coefficients.json';
const member = (zip, name) => execFileSync('unzip', ['-p', zip, name], {maxBuffer:32*1024*1024});

async function download(page, button, filename) {
  const pending = page.waitForEvent('download', {timeout:12000});
  await button.click();
  const file = await pending;
  assert.equal(file.suggestedFilename(), filename);
  return file.path();
}

async function copyFiles(page, frame, expected) {
  await frame.getByRole('heading', {name:'Copy product pricing',exact:true}).waitFor();
  const prior = await frame.getByRole('table', {name:'Target before copy'}).locator('tbody tr').allTextContents();
  const after = await frame.getByRole('table', {name:'Source and target after copy'}).locator('tbody tr').allTextContents();
  assert.match(prior[0], /55/);
  assert.match(prior[1], /Tier rate8/);
  assert.match(after[0], /100/);
  assert.match(after[1], /Tier rate10/);
  for (const name of [model,replay]) {
    const exported = await download(page, frame.locator(`a[download="${name}"]`), name);
    assert.deepEqual(readFileSync(exported), expected[name]);
  }
}

(async () => {
  const scratch = mkdtempSync(join(tmpdir(),'ca-copy-pricing-hosted-'));
  const local = name => join(scratch,name);
  const env = {...process.env,PYTHONDONTWRITEBYTECODE:'1'};
  const python = args => execFileSync('python3',args,{cwd:project,env});
  let server, browser;
  try {
    python(['examples/make_base_tier_pricing_demo.py',scratch,'--product-copy']);
    const capture=local('base-tier-monthly.rdw'), source=local('base-tier-monthly-model.json'),
      map=fixture('synthetic70-map.csv'), activity=local('base-tier-activity.csv');
    const cli=local('cli.zip'), monthlyInput=fixture('copy-product-pricing-monthly.json');
    python(['cost_analyzer.py',capture,'--model',source,'--map',map,'--activity',activity,'--show-prices',
      '--adjust-cost-coefficients',monthlyInput,'--out',cli]);
    const assets=Object.fromEntries([model,replay,audit].map(name=>[name,member(cli,name)]));
    const plan=local('plan.zip');
    python(['cost_analyzer.py',fixture('gp-control.rdw'),'--model',local('base-tier-planning-model.json'),
      '--map',fixture('committee-job-map.csv'),'--show-prices','--derive-profiles','--adjust-cost-coefficients',
      fixture('copy-product-pricing-planning.json'),'--out',plan]);
    server=spawn('python3',['-m','http.server','0','--bind','127.0.0.1'],{cwd:project,env:{...env,PYTHONUNBUFFERED:'1'}});
    const port=await new Promise((accept,reject)=>{
      const timeout=setTimeout(()=>reject(Error('HTTP server did not start')),8000);
      server.stdout.on('data', chunk=>{
        const match=String(chunk).match(/port (\d+)/);
        if(match) {clearTimeout(timeout);accept(match[1]);}
      });
      server.on('error',reject);
    });
    browser=await chromium.launch({executablePath:process.env.COST_ANALYZER_COEFFICIENT_CHROMIUM,
      headless:true,args:['--no-sandbox','--no-proxy-server']});
    const context=await browser.newContext({acceptDownloads:true});
    const page=await context.newPage();
    await page.goto('http://127.0.0.1:'+port+'/SMF-Workbench.html');
    await page.locator('#files').setInputFiles(capture);
    await page.locator('#results').waitFor({state:'visible'});
    await page.locator('#advanced > summary').click();
    const input=name=>page.locator(`#full-form input[name="${name}"]`);
    await input('model').setInputFiles(source);
    await input('mapping').setInputFiles(map);
    await input('activity').setInputFiles(activity);
    await input('show_prices').check();
    const frame=page.frameLocator('#full-links iframe');
    const iframe=name=>page.locator(`#full-links iframe[data-loaded="${name}"]`);
    const copy=()=>frame.getByRole('link',{name:/Copy product pricing/});
    const upload=(field, name, buffer)=>input(field).setInputFiles({name,mimeType:'application/json',buffer});
    async function run() {
      const archive = '#full-links a[download="report.zip"]';
      const previous = await page.locator(archive).evaluateAll(nodes=>nodes[0]?.getAttribute('href')??null);
      await page.locator('#run-full').click();
      // The form reads uploads asynchronously before removing the old frame.
      await page.waitForFunction(([selector, previous])=>{
        const url=document.querySelector(selector)?.getAttribute('href');
        return url && url!==previous;
      },[archive,previous],{timeout:65000});
      await iframe('summary.html').waitFor({timeout:65000});
    }
    async function monthlyCsv(charge) {
      await frame.locator('[data-view="monthly"]').click();
      const rows=frame.locator('#monthReport tbody tr');
      const row=id=>rows.filter({has:frame.getByRole('cell',{name:id,exact:true})}).first();
      const chargeCol=(await frame.locator('#monthReport th').allTextContents())
        .findIndex(label=>label.startsWith('Scenario charge'));
      assert.ok(chargeCol>=0);
      for (const [id,value] of [['AT-TIER',120],['ABOVE-TIER',charge]]) {
        assert.equal(Number(await row(id).locator('td').nth(chargeCol).textContent()),value);
      }
      return readFileSync(await download(page,frame.locator('#monthCsv'),'mlc-summary-2024-01.csv'));
    }
    await run();
    assert.equal(await copy().count(),0);
    await monthlyCsv(108);
    await input('cost_coefficient_adjustment').setInputFiles(monthlyInput);
    await run();
    await copy().click();
    await iframe('cost-coefficients.html').waitFor();
    await copyFiles(page,frame,assets);
    await frame.getByRole('link',{name:'Capacity report'}).click();
    await iframe('summary.html').waitFor();
    const changed=await monthlyCsv(123);
    const originalZip=await download(page,page.locator('#full-links a[download="report.zip"]'),'report.zip');
    for(const name of [model,replay,audit,'capacity.json']) {
      assert.deepEqual(member(originalZip,name), member(cli,name));
    }
    await upload('model',model,assets[model]);
    await input('cost_coefficient_adjustment').setInputFiles([]);
    await run();
    assert.equal(await copy().count(),0);
    assert.deepEqual(await monthlyCsv(123),changed);
    await input('model').setInputFiles(source);
    await upload('cost_coefficient_adjustment',replay,assets[replay]);
    await run();
    assert.equal(await copy().count(),1);
    assert.deepEqual(await monthlyCsv(123),changed);
    await input('show_prices').uncheck();
    await run();
    assert.equal(await copy().count(),0);
    await frame.locator('[data-view="monthly"]').click();
    assert.equal(await frame.getByRole('columnheader',{name:/Scenario charge/}).count(),0);
    await context.setOffline(true);
    const offline=await context.newPage();
    await offline.setContent(readFileSync(join(project,'Start.html'),'utf8'));
    await offline.locator('nav a[href="#copy-pricing-cost-coefficients"]').click();
    await copyFiles(offline,offline.frameLocator('#copy-pricing-cost-coefficients'),
      Object.fromEntries([model,replay].map(name=>[name,member(plan,name)])));
    console.log('Hosted copy, scoped prices, bound and model-only replay, price masking and portable downloads passed.');
  } finally {
    await browser?.close();
    server?.kill();
    rmSync(scratch,{recursive:true,force:true});
  }
})().catch(error=>{console.error(error);process.exitCode=1;});
