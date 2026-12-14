/* Run the ordinary upload and portable LPAR migration reports with real Chromium downloads. */
const assert = require('node:assert/strict');
const {execFileSync,spawn} = require('node:child_process');
const {mkdtempSync,readFileSync,rmSync} = require('node:fs');
const {tmpdir} = require('node:os');
const {join,resolve} = require('node:path');
const {chromium} = require('playwright');

const project = resolve(__dirname,'..');

async function verify(page,frame,archive) {
  await frame.getByRole('heading',{name:'LPAR migration plan',exact:true}).waitFor();
  assert.deepEqual(await frame.locator('#migration-totals tbody td').allTextContents(),['160','100','60','0']);
  const rows = frame.locator('#migration-peaks tbody tr');
  assert.deepEqual((await rows.first().locator('td').allTextContents()).slice(1,4),['CPC total','80','50']);
  assert.deepEqual((await rows.nth(4).locator('td').allTextContents()).slice(1,4),['CPC total','80','95']);
  assert.match(await frame.locator('#migration-outcome').textContent(), /does not fit/);
  assert.deepEqual((await frame.locator('#migration-hours tbody tr').nth(3).locator('td').allTextContents()).slice(5),
    ['60','60','0','240','180','0']);
  await frame.locator('summary', {hasText:'3931-02-0000000000000002 · TARGET-LICENSED'}).click();
  const detail = frame.locator('details[open]').filter({hasText:'3931-02-0000000000000002 · TARGET-LICENSED'});
  await detail.getByText('Modeled peak UTC end(s), exclusive — 2025-01-10T10:00:00+00:00.').waitFor();
  assert.ok((await detail.locator('tbody tr').first().textContent()).includes('DEMOA1, DEMOA2'));
  for (const name of ['lpar-migration.csv','lpar-migration-input.json']) {
    const [download] = await Promise.all([
      page.waitForEvent('download',{timeout:10000}), frame.locator(`a[download="${name}"]`).click()
    ]);
    assert.equal(download.suggestedFilename(),name);
    assert.deepEqual(readFileSync(await download.path()),execFileSync('unzip',['-p',archive,name]));
  }
}

(async()=>{
  const temp=mkdtempSync(join(tmpdir(),'lpar-migration-hosted-'));
  const input=suffix=>join(temp,'lpar-migration-'+suffix);
  const archive=join(temp,'report.zip');
  let server,browser;
  try {
    execFileSync('python3',['examples/make_lpar_migration.py',temp],{cwd:project});
    execFileSync('python3',['cost_analyzer.py',input('capture.rdw'),'--model',input('model.json'),'--map',input('sid-map.csv'),
      '--lpar-migration',input('plan.json'),'--out',archive],{cwd:project});
    server=spawn('python3',['-m','http.server','0','--bind','127.0.0.1'],{cwd:project,env:{...process.env,PYTHONUNBUFFERED:'1'}});
    const port=await new Promise((resolve,reject)=>{
      const timeout=setTimeout(()=>reject(new Error('Cannot start local report server')),8000);
      server.stdout.on('data',data=>{
        const match=String(data).match(/port ([0-9]+)/);
        if(match){clearTimeout(timeout);resolve(match[1]);}
      });
      server.on('error',reject);
    });
    browser=await chromium.launch({executablePath:process.env.COST_ANALYZER_LPAR_MIGRATION_CHROMIUM,
      headless:true,args:['--no-proxy-server']});
    const page=await browser.newPage({acceptDownloads:true});
    const origin='http://127.0.0.1:'+port;
    await page.goto(origin+'/SMF-Workbench.html');
    await page.locator('#files').setInputFiles(input('capture.rdw'));
    await page.locator('#results').waitFor({state:'visible'});
    await page.locator('#advanced > summary').click();
    await page.locator('#model').setInputFiles(input('model.json'));
    await page.locator('#full-form input[name="mapping"]').setInputFiles(input('sid-map.csv'));
    await page.locator('#full-form input[name="lpar_migration"]').setInputFiles(input('plan.json'));
    await page.locator('#run-full').click();
    await page.locator('#full-links iframe[data-loaded="summary.html"]').waitFor({timeout:45000});
    const frame=page.frameLocator('#full-links iframe');
    await frame.locator('a[href="lpar-migration.html"]').click();
    await page.locator('#full-links iframe[data-loaded="lpar-migration.html"]').waitFor();
    await verify(page,frame,archive);
    const [zip]=await Promise.all([page.waitForEvent('download',{timeout:10000}),page.locator('#full-links a[download="report.zip"]').click()]);
    assert.deepEqual(execFileSync('unzip',['-p',await zip.path(),'lpar-migration.json']),
      execFileSync('unzip',['-p',archive,'lpar-migration.json']));
    await page.goto(origin+'/Start.html#lpar-migration-lpar-migration');
    await verify(page,page.frameLocator('#lpar-migration-lpar-migration'),archive);
    console.log('Hosted and portable whole-LPAR migration reports, scoped details and exact CLI-equivalent downloads verified.');
  } finally {
    await browser?.close();
    server?.kill();
    rmSync(temp,{recursive:true,force:true});
  }
})().catch(error=>{console.error(error);process.exitCode=1;});
