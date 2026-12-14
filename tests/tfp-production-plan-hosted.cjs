/* Actual hosted Pyodide and portable report download acceptance. Requires Playwright. */
const assert = require('node:assert/strict');
const {mkdtempSync, readFileSync, rmSync} = require('node:fs');
const {spawn, execFileSync} = require('node:child_process');
const {tmpdir} = require('node:os');
const {join, resolve} = require('node:path');
const {chromium} = require('playwright');

const project = resolve(__dirname, '..');

async function verifyPlan(page, frame, expected, cumulativeCsv, prices) {
  await frame.getByRole('heading', {name:'TFP Production plan', exact:true}).waitFor();
  const balance = 'Observed through 2024-12: 31 MSU. Annual balance: 94 MSU for 9 remaining months. Forecast only: 90 MSU baseline, 97.55 MSU modeled.';
  assert.equal(await frame.locator('#tfpRemaining').innerText(), balance);
  assert.deepEqual((await frame.locator('#tfpCrossing').innerText()).split('\n').slice(1), [
    'Baseline: no crossing (121 MSU for the year).',
    'Modeled: 2025-09 (forecast), 128.55 MSU after 118.55 MSU in 2025-08.'
  ]);
  const table = frame.getByRole('table', {name:'Annual comparison'});
  assert.deepEqual(await table.locator('tbody tr').first().locator('th,td').allTextContents(),
                   ['12-month consumption (MSU)', '121', '128.55', '7.55']);
  const overage = table.getByRole('row', {name:/^Illustrative annual overage/});
  if (prices) {
    assert.deepEqual(await overage.locator('th,td').allTextContents(), ['Illustrative annual overage (USD)', '0', '8.52', '8.52']);
  } else {
    assert.equal(await overage.count(), 0);
  }
  const month = frame.getByRole('table', {name:'Monthly Production plan'}).locator('tbody tr');
  assert.equal(await month.count(), 12);
  assert.deepEqual(await month.first().locator('th,td').allTextContents(),
                   ['2024-10', 'Observed', 'Operator supplied', '0', '0', '0', '—']);
  assert.deepEqual(await month.nth(4).locator('th,td').allTextContents(),
                   ['2025-02', 'Forecast', 'Operator supplied', '10', '12.55', '2.55', '125.5']);
  await frame.locator('#tfpResets summary').click();
  const resets = frame.locator('#tfpResets tbody tr');
  assert.equal(await resets.count(), 9);
  for (const [index, cells, charge] of [
    [0, ['2025-01','15','10','123.55','-1.45'], '0'],
    [1, ['2025-02','12.55','10','126','1'], '2.4'],
    [2, ['2025-03','10','10','128.55','3.55'], '8.52']
  ]) {
    assert.deepEqual(await resets.nth(index).locator('th,td').allTextContents(), prices ? [...cells, charge] : cells);
  }
  await frame.locator('#tfpLimits summary').click();
  const target = frame.getByLabel('Forecast month', {exact:true});
  assert.deepEqual(await target.locator('option').allTextContents(), Array.from({length:9}, (_, i) => '2025-0'+(i+1)));
  const result = frame.locator('#tfpLimits [data-month]:not([hidden])');
  assert.equal(await result.innerText(), 'Modeled for 2025-01: 15 MSU. Other months combined: 113.55 MSU. Maximum for 2025-01: 11.45 MSU.');
  await target.selectOption('2025-02');
  assert.equal(await result.innerText(), 'Modeled for 2025-02: 12.55 MSU. Other months combined: 116 MSU. Maximum for 2025-02: 9 MSU.');
  const experiment = frame.locator('#tfpExperiment');
  await experiment.locator('summary').click();
  const fields = experiment.locator('input');
  assert.equal(await fields.count(), 9);
  const jan = experiment.getByLabel('2025-01 forecast percent');
  const feb = experiment.getByLabel('2025-02 forecast percent');
  const check = async (total, excess, charge) => {
    const text = 'Experimental year: '+total+' MSU. Over/under entitlement: '+excess+' MSU.';
    assert.equal(await experiment.locator('output').innerText(),
                 prices ? text+' Illustrative annual overage: '+charge+' USD.' : text);
  };
  assert.equal(await experiment.getAttribute('data-rate'), prices ? '2.4' : null);
  await check('128.55','3.55','8.52');
  await feb.fill('100');
  await jan.fill('115');
  await check('122.5','-2.5','0');
  await feb.fill('125.5');
  await check('125.05','0.05','0.12');
  await jan.fill('114.50000000000000000001');
  await check('125.000000000000000000001','0.000000000000000000001','0.0000000000000000000024');
  await jan.fill('114.5');
  await check('125','0','0');
  assert.equal(await table.locator('tbody tr').first().locator('td').nth(1).innerText(), '128.55');
  for (const bad of ['','-1','1e2','1'.repeat(129)]) {
    await jan.fill(bad);
    assert.match(await experiment.locator('output').innerText(), /^Enter a nonnegative/);
  }
  await feb.fill('0');
  await experiment.getByRole('button').click();
  assert.equal(await jan.inputValue(), '150');
  assert.equal(await feb.inputValue(), '125.5');
  await check('128.55','3.55','8.52');
  const allocation = frame.getByRole('table', {name:'Monthly entitlement allocation'}).locator('tbody tr');
  assert.equal(await allocation.count(), 12);
  assert.deepEqual(await allocation.nth(2).locator('th,td').allTextContents(),
                   ['2024-12', '2024-12-02', '2025-01-02', '9', '11.25']);
  assert.deepEqual(await allocation.nth(3).locator('th,td').allTextContents(),
                   ['2025-01', '2025-01-02', '2025-02-02', '8', '10']);
  const pending = page.waitForEvent('download', {timeout:8000});
  await frame.locator('a[download="tfp-production-plan.csv"]').click();
  const exported = await pending;
  assert.equal(exported.suggestedFilename(), 'tfp-production-plan.csv');
  assert.deepEqual(readFileSync(await exported.path()), expected);
  const through = frame.getByLabel('Through usage month');
  await through.waitFor();
  assert.equal(await through.inputValue(), '2024-12');
  const checkpoint = frame.locator('.tfpCumulativeCheckpoint:not([hidden])');
  const amounts = () => checkpoint.locator('tbody td').allTextContents();
  assert.deepEqual(await amounts(), ['31', '31.25', '-0.25']);
  assert.match(await checkpoint.locator('.tfpCumulativeWindow').textContent(), /2024-10-02.*2025-01-02/);
  await through.selectOption('2025-01');
  assert.equal(await frame.locator('#tfpRemaining').innerText(), balance);
  assert.deepEqual(await amounts(), ['—', '41.25', '—']);
  assert.match(await checkpoint.locator('.tfpCumulativeCoverage').textContent(), /3 of 4 months observed\. Forecast months: 2025-01/);
  const cumulativeDownload = page.waitForEvent('download', {timeout:8000});
  await frame.locator('a[download="tfp-production-cumulative.csv"]').click();
  const cumulative = await cumulativeDownload;
  assert.equal(cumulative.suggestedFilename(), 'tfp-production-cumulative.csv');
  assert.deepEqual(readFileSync(await cumulative.path()), cumulativeCsv);
}

(async () => {
  const work = mkdtempSync(join(tmpdir(), 'tfp-production-plan-hosted-'));
  const path = name => join(work, name);
  let server, browser;
  try {
    execFileSync('python3', ['examples/make_tfp_plan_demo.py',work], {cwd:project});
    execFileSync('python3', ['cost_analyzer.py',path('tfp-usage.rdw'),'--model',path('tfp-plan.json'),
      '--map',path('tfp-usage.csv'),'--show-prices','--out',path('report.zip')], {cwd:project});
    const expected = execFileSync('unzip',['-p',path('report.zip'),'tfp-production-plan.csv']);
    const cumulativeCsv = execFileSync('unzip',['-p',path('report.zip'),'tfp-production-cumulative.csv']);
    const canonical = JSON.parse(execFileSync('unzip',['-p',path('report.zip'),'tfp-production-plan.json']));
    server = spawn('python3',['-m','http.server','0','--bind','127.0.0.1'], {
      cwd:project,env:{...process.env,PYTHONUNBUFFERED:'1'}
    });
    const port = await new Promise((resolve,reject)=>{
      const timeout = setTimeout(()=>reject(new Error('Local HTTP server did not start')),8000);
      server.stdout.on('data',chunk=>{
        const match=String(chunk).match(/port ([0-9]+)/);
        if(match){clearTimeout(timeout);resolve(match[1]);}
      });
      server.on('error',reject);
    });
    browser = await chromium.launch({executablePath:process.env.COST_ANALYZER_TFP_CHROMIUM,
      headless:true,args:['--no-proxy-server']});
    const page = await browser.newPage({acceptDownloads:true});
    const origin = 'http://127.0.0.1:'+port;
    await page.goto(origin+'/SMF-Workbench.html');
    await page.locator('#files').setInputFiles(path('tfp-usage.rdw'));
    await page.locator('#results').waitFor({state:'visible'});
    await page.locator('#advanced > summary').click();
    await page.locator('#model').setInputFiles(path('tfp-plan.json'));
    await page.locator('#full-form input[name="mapping"]').setInputFiles(path('tfp-usage.csv'));
    const frame = page.frameLocator('#full-links iframe');
    for (const prices of [false, true]) {
      await page.locator('#full-form input[name="show_prices"]').setChecked(prices);
      await page.locator('#run-full').click();
      await page.locator('#full-links iframe[data-loaded="summary.html"]').waitFor({timeout:45000});
      await frame.locator('a[href="tfp-production-plan.html"]').click();
      await page.locator('#full-links iframe[data-loaded="tfp-production-plan.html"]').waitFor();
      await verifyPlan(page, frame, expected, cumulativeCsv, prices);
      const zip = page.waitForEvent('download', {timeout:8000});
      await page.locator('#full-links a[download="report.zip"]').click();
      const contents = JSON.parse(execFileSync('unzip',['-p',await (await zip).path(),'tfp-production-plan.json']));
      if (prices) {
        assert.deepEqual(contents, canonical);
      } else {
        assert.deepEqual(contents.forecast_resets, canonical.forecast_resets.map(({annual_overage_charge, ...usage}) => usage));
        assert.deepEqual(contents.forecast_limits, canonical.forecast_limits);
        assert.deepEqual(contents.months, canonical.months);
        assert.deepEqual(contents.cumulative, canonical.cumulative);
        assert.equal(contents.annual.entitlement_msu, '125');
        assert.equal(contents.annual.entitlement_distribution_source, 'default');
        assert.equal(contents.annual.currency, undefined);
        assert.equal(contents.annual.overage_per_msu, undefined);
        assert.equal(contents.annual.modeled_overage_charge, undefined);
      }
    }
    await page.goto(origin+'/Start.html#annual-tfp-tfp-production-plan');
    await page.context().setOffline(true);
    await verifyPlan(page, page.frameLocator('#annual-tfp-tfp-production-plan'), expected, cumulativeCsv, true);
    console.log('CLI, hosted Workbench, and offline Start.html match on Production checkpoints, dated allocations and both CSVs. Hosted price visibility verified.');
  } finally {
    await browser?.close();
    server?.kill();
    rmSync(work,{recursive:true,force:true});
  }
})().catch(error=>{console.error(error);process.exitCode=1;});
