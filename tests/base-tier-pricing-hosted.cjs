/* Actual hosted uploads, selected CSV downloads, and offline exact-planner check. */
const assert = require('node:assert/strict');
const {execFileSync,spawn} = require('node:child_process');
const {mkdtempSync,readFileSync,rmSync} = require('node:fs');
const {tmpdir} = require('node:os');
const {join,resolve} = require('node:path');
const {chromium} = require('playwright');

const project=resolve(__dirname,'..');
const fixture=name=>resolve(project,'examples',name);
const unzip=(path,name)=>execFileSync('unzip',['-p',path,name],{maxBuffer:32*1024*1024});
const csvRows=path=>JSON.parse(execFileSync('python3',['-c',
  'import csv, json, sys; print(json.dumps(list(csv.DictReader(open(sys.argv[1],encoding="utf-8-sig",newline="")))))',path]));

async function download(page,button){
  const [file] = await Promise.all([page.waitForEvent('download',{timeout:12000}),button.click()]);
  return file;
}

async function verifyPlanner(frame){
  const price=frame.locator('#policy-money tr').filter({hasText:'DEMO-REGISTERED'});
  await price.first().waitFor();
  assert.deepEqual((await price.locator('td').allTextContents()).slice(1),['330 DEMO','330 DEMO','330 DEMO','0 DEMO','0 DEMO']);
  await frame.locator('#policy-evaluation-table').selectOption('Site renewal');
  assert.deepEqual((await price.locator('td').allTextContents()).slice(1),['432.5 DEMO','432.5 DEMO','432.5 DEMO','0 DEMO','0 DEMO']);
  assert.match(await frame.locator('#policy-table-note').textContent(),/Scenario tariff override/);
}

(async()=>{
  const temp=mkdtempSync(join(tmpdir(),'base-tier-hosted-'));
  const local=name=>join(temp,name);
  let server,browser;
  try{
    execFileSync('python3',['examples/make_base_tier_pricing_demo.py',temp],{cwd:project});
    const cli=local('visible-cli.zip');
    execFileSync('python3',['cost_analyzer.py',local('base-tier-monthly.rdw'),'--model',local('base-tier-monthly-model.json'),
      '--map',fixture('synthetic70-map.csv'),'--activity',local('base-tier-activity.csv'),'--show-prices','--out',cli],{cwd:project});
    server=spawn('python3',['-m','http.server','0','--bind','127.0.0.1'],{cwd:project,env:{...process.env,PYTHONUNBUFFERED:'1'}});
    const port=await new Promise((resolve,reject)=>{
      const timer=setTimeout(()=>reject(new Error('Local report server did not start')),8000);
      server.stdout.on('data',chunk=>{
        const match=String(chunk).match(/port ([0-9]+)/);
        if(match){clearTimeout(timer);resolve(match[1]);}
      });
      server.on('error',reject);
    });
    browser=await chromium.launch({executablePath:process.env.COST_ANALYZER_BASE_TIER_CHROMIUM,
      headless:true,args:['--no-proxy-server']});
    const page=await browser.newPage({acceptDownloads:true});
    const origin='http://127.0.0.1:'+port;
    const frame=page.frameLocator('#full-links iframe');
    async function prepare(capture,model,map){
      await page.goto(origin+'/SMF-Workbench.html');
      await page.locator('#files').setInputFiles(capture);
      await page.locator('#results').waitFor({state:'visible'});
      await page.locator('#advanced > summary').click();
      await page.locator('#model').setInputFiles(model);
      await page.locator('#full-form input[name=mapping]').setInputFiles(map);
    }
    async function run(prices){
      await page.locator('#full-form input[name=show_prices]').setChecked(prices);
      await page.locator('#run-full').click();
      await page.locator('#full-links iframe[data-loaded="summary.html"]').waitFor({timeout:65000});
    }
    await prepare(local('base-tier-monthly.rdw'),local('base-tier-monthly-model.json'),fixture('synthetic70-map.csv'));
    await page.locator('#full-form input[name=activity]').setInputFiles(local('base-tier-activity.csv'));
    for (const visible of [true,false]){
      await run(visible);
      await frame.locator('[data-view=monthly]').click();
      await frame.locator('#monthTitle').waitFor();
      let canonicalFebruary;
      for (const month of ['2024-01','2024-02']){
        if(month.endsWith('02'))await frame.locator('#usageMonth').selectOption(month);
        await frame.getByRole('heading',{name:'Usage month '+month,exact:true}).waitFor();
        if(visible){
          await frame.getByRole('columnheader',{name:'Applied base charge (DEMO)',exact:true}).waitFor();
          await frame.getByRole('cell',{name:month.endsWith('01')?'120':'139.25',exact:true}).first().waitFor();
        }else{
          assert.equal(await frame.getByRole('columnheader',{name:'Applied base charge (DEMO)',exact:true}).count(),0);
        }
        const file=await download(page,frame.locator('#monthCsv'));
        assert.equal(file.suggestedFilename(),'mlc-summary-'+month+'.csv');
        const filePath=await file.path();
        if(month.endsWith('02'))canonicalFebruary=readFileSync(filePath);
        const exported=csvRows(filePath);
        const row=exported.find(r=>r.CPC==='CPC-A'&&r.Scope==='AT-TIER');
        assert.equal(row['Peak MSU'],month.endsWith('01')?'10 [1]':'11 [1]');
        assert.equal(row['Billing month'],month.endsWith('01')?'2024-04':'2024-05');
        if(visible){
          assert.deepEqual([row['Applied base charge (DEMO)'],row['Tiered usage charge (DEMO)'],row['Scenario charge (DEMO)']],
            month.endsWith('01')?['100','20','120']:['110','29.25','139.25']);
        }else{
          assert.equal(row['Cost table'],undefined);
          assert.equal(row['Scenario charge (DEMO)'],undefined);
          assert.equal(row['Applied base charge (DEMO)'],undefined);
        }
      }
      const impact=frame.locator('#monthImpact');
      assert.equal(await impact.isVisible(),visible);
      const comparison=frame.locator('#monthComparison');
      assert.equal(await comparison.isVisible(),visible);
      if(visible){
        await frame.locator('#monthPricingScope').selectOption(JSON.stringify(['CPC-A','AT-TIER']));
        await comparison.locator('summary').click();
        await comparison.locator('#monthPriceA').selectOption('Site scenario');
        await comparison.locator('#monthPriceB').selectOption('Site renewal');
        await impact.locator('summary').click();
        await impact.locator('select').selectOption('DEMOA1');
        await impact.locator('input').fill('10');
        await impact.getByRole('button',{name:'Compare products'}).click();
        const row=impact.locator('tbody tr').filter({hasText:'AT-TIER'});
        assert.deepEqual(await row.locator('td').allTextContents(),['AT-TIER','11','10','139.25','135','-4.25','']);
        const savings=comparison.locator('#monthSavingsResult');
        assert.deepEqual(await savings.locator('td').allTextContents(),
          ['Site scenario','123','120','3','','Site renewal','139.25','135','4.25','']);
        assert.match(await frame.locator('#monthPricingBasis').textContent(),/Site renewal/);
        assert.deepEqual(readFileSync(await (await download(page,frame.locator('#monthCsv'))).path()),canonicalFebruary);
      }
      await frame.locator('#monthLocale').selectOption('fr-FR');
      await frame.locator('#monthFormatNote').waitFor();
      assert.match(await frame.locator('#monthPeriod').textContent(),/02\/03\/2024 00:00:00 site local exclusive/);
      if(visible){
        await frame.getByRole('cell',{name:/^139,25\s+DEMO$/}).first().waitFor();
      }else{
        assert.equal(await frame.getByRole('columnheader',{name:'Applied base charge (DEMO)',exact:true}).count(),0);
      }
      const localizedCsv=await download(page,frame.locator('#monthCsv'));
      assert.deepEqual(readFileSync(await localizedCsv.path()),canonicalFebruary);
      const zip=await download(page,page.locator('#full-links a[download="report.zip"]'));
      assert.deepEqual(unzip(await zip.path(),'capacity.json'),unzip(cli,'capacity.json'));
      const pageSource=unzip(await zip.path(),'summary.html').toString('utf8');
      assert.equal(pageSource.includes('Site renewal'),visible);
    }

    await prepare(fixture('gp-control.rdw'),local('base-tier-planning-model.json'),fixture('committee-job-map.csv'));
    await page.locator('#full-form input[name=derive_profiles]').check();
    await run(true);
    await frame.locator('a[href="planning.html"]').filter({hasText:'Model product peaks'}).click();
    await page.locator('#full-links iframe[data-loaded="planning.html"]').waitFor();
    await verifyPlanner(frame);
    await page.goto(origin+'/Start.html#base-tier-planning');
    await verifyPlanner(page.frameLocator('#base-tier-planning'));
    console.log('Hosted monthly prices, localized display, canonical CSV, price masking, unchanged raw archive, and hosted/offline planning verified.');
  }finally{
    await browser?.close();
    server?.kill();
    rmSync(temp,{recursive:true,force:true});
  }
})().catch(error=>{console.error(error);process.exitCode=1;});
