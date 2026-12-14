/* Real Chromium CSV and PDF from the normal CLI archive, plus the packaged offline report. */
const assert = require('node:assert/strict');
const {execFileSync} = require('node:child_process');
const {mkdtempSync, readFileSync, rmSync} = require('node:fs');
const {tmpdir} = require('node:os');
const {join, resolve} = require('node:path');
const {chromium} = require('playwright');
const project = resolve(__dirname,'..');

async function csv(page, ui, selector = '#monthCsv', expectedName = 'mlc-summary-2024-02.csv') {
  const pending = page.waitForEvent('download', {timeout:8000});
  await ui.locator(selector).click();
  const download = await pending;
  assert.equal(download.suggestedFilename(), expectedName);
  return readFileSync(await download.path());
}

(async () => {
  const tmp = mkdtempSync(join(tmpdir(),'monthly-locale-browser-'));
  const path = name=>join(tmp,name);
  const env = {...process.env, PYTHONDONTWRITEBYTECODE:'1'};
  const run = args=>execFileSync('python3',args,{cwd:project,env});
  const member = (archive, name)=>execFileSync('unzip',['-p',archive,name],{maxBuffer:20*1024*1024});
  let browser;
  try {
    run(['examples/make_monthly_locale_demo.py',tmp]);
    const report=path('report.zip');
    run(['cost_analyzer.py',path('monthly-locale.rdw'),path('monthly-locale89.rdw'),'--model',path('monthly-locale-model.json'),
      '--map','examples/synthetic70-map.csv','--show-prices','--out',report]);
    const plex=path('plex.zip');
    run(['cost_analyzer.py','examples/pricingplex-mvm-70.rdw','examples/pricingplex-mvm-89.rdw',
      '--model','examples/pricingplex-mvm-model.json','--map','examples/synthetic70-map.csv','--out',plex]);
    browser=await chromium.launch({executablePath:process.env.COST_ANALYZER_MONTHLY_LOCALE_CHROMIUM,headless:true,
      args:['--no-sandbox','--no-proxy-server']});
    const context=await browser.newContext({acceptDownloads:true, timezoneId:'Pacific/Auckland'});
    await context.route('http://workbench.test/**', route=>{
      const archive=new URL(route.request().url()).pathname==='/plex.html'?plex:report;
      return route.fulfill({contentType:'text/html; charset=utf-8',body:member(archive,'summary.html')});
    });
    const page=await context.newPage();
    const scope='http://workbench.test/report.html#monthly?usage=2024-02&cpc=CPC-A';
    await page.goto(scope);
    assert.equal(await page.locator('#monthLocale').inputValue(),'');
    const canonical=await csv(page,page);
    assert.match(canonical.toString(), /"9007199254740993\.125"/);
    for (const locale of ['en-US','fr-FR']) {
      await page.locator('#monthLocale').selectOption(locale);
      await page.waitForURL(scope+'&locale='+locale);
      assert.deepEqual(await csv(page,page),canonical);
    }
    const price=page.locator('#monthReport tbody tr').nth(1).locator('td').nth(7);
    assert.equal(await price.textContent(),'9\u202f007\u202f199\u202f254\u202f740\u202f993,125\u00a0DEMO');
    await page.reload();
    assert.equal(await page.locator('#monthLocale').inputValue(),'fr-FR');
    assert.match(await page.locator('#monthPeriod').textContent(),/02\/03\/2024 00:00:00 site local exclusive/);
    await page.evaluate(()=>{window.print=()=>{};document.getElementById('monthPdf').click()});
    await page.emulateMedia({media:'print'});
    assert.equal(await page.locator('#monthLocale').isHidden(),true);
    const widths=await page.locator('#monthReport thead th').evaluateAll(th=>th.map(c=>c.getBoundingClientRect().width));
    assert.ok(widths.every(width=>width>30),JSON.stringify(widths));
    assert.ok(widths.slice(7,10).every(width=>width>65),JSON.stringify(widths));
    const pdf=path('monthly.pdf');
    await page.pdf({path:pdf,preferCSSPageSize:true,format:'A4'});
    const printable=execFileSync('pdftotext',['-layout',pdf,'-'],{encoding:'utf8'});
    assert.match(printable,/Reporting format fr-FR/);
    assert.match(printable,/02\/03\/2024 00:00:00 site local exclusive/);
    assert.match(printable,/DEMO/);

    const plexPage=await context.newPage();
    await plexPage.goto('http://workbench.test/plex.html#monthly?usage=2025-01&locale=fr-FR');
    const family=await plexPage.locator('#plexScope option').evaluateAll(options=>options.find(o=>o.textContent.includes('(MVM family)')).value);
    await plexPage.locator('#plexScope').selectOption(family);
    assert.match(await plexPage.locator('#plexHours').textContent(),/site local/);
    assert.match(await plexPage.locator('#plexHours').textContent(),/01\/02\/2025 20:00:00 UTC/);
    const frPlex=await csv(plexPage,plexPage,'#plexCsv','pricing-plex-mvm-family-2025-01.csv');
    await plexPage.locator('#monthLocale').selectOption('en-US');
    await plexPage.waitForURL(/locale=en-US$/);
    assert.equal(await plexPage.locator('#plexScope').inputValue(),family);
    assert.deepEqual(await csv(plexPage,plexPage,'#plexCsv','pricing-plex-mvm-family-2025-01.csv'),frPlex);

    const offline=await context.newPage();
    await context.setOffline(true);
    await offline.setContent(readFileSync(resolve(project,'Start.html'),'utf8'));
    await offline.locator('nav a[href="#usage-period-summary"]').click();
    const f=offline.frameLocator('#usage-period-summary');
    await f.locator('[data-view="monthly"]').click();
    await f.locator('#monthLocale').selectOption('fr-FR');
    assert.match(await f.locator('#monthPeriod').textContent(),/02\/02\/2024 00:00:00 site local exclusive/);
    console.log('Actual CSVs, localized print, verified UTC and site-local clocks, and the packaged offline report passed.');
  } finally {
    await browser?.close();
    rmSync(tmp,{recursive:true,force:true});
  }
})().catch(error=>{console.error(error);process.exitCode=1;});
