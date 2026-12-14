/* Run the ordinary upload and portable LPAR clone reports with real Chromium downloads. */
const assert = require('node:assert/strict');
const {execFileSync,spawn} = require('node:child_process');
const {mkdtempSync,readFileSync,rmSync} = require('node:fs');
const {tmpdir} = require('node:os');
const {join,resolve} = require('node:path');
const {chromium} = require('playwright');

const project = resolve(__dirname,'..');

async function verify(page,frame,archive) {
  await frame.getByRole('heading',{name:'LPAR clone plan',exact:true}).waitFor();
  assert.deepEqual(await frame.locator('#clone-totals tbody td').allTextContents(),['5','5','160','160']);
  const rows = frame.locator('#clone-peaks tbody tr');
  assert.deepEqual((await rows.first().locator('td').allTextContents()).slice(1,4),['CPC total','80','80']);
  assert.deepEqual((await rows.nth(4).locator('td').allTextContents()).slice(1,4),['CPC total','80','110']);
  assert.deepEqual((await frame.locator('#clone-hours tbody tr').nth(3).locator('td').allTextContents()).slice(3),
    ['120','120','120','120','120','240','120']);
  await frame.locator('summary',{hasText:'3931-02-0000000000000002 · TARGET-LICENSED'}).click();
  const detail=frame.locator('details[open]').filter({hasText:'3931-02-0000000000000002 · TARGET-LICENSED'});
  await detail.getByText('Modeled peak end(s), UTC exclusive — 2025-01-10T10:00:00+00:00.').waitFor();
  assert.ok((await detail.locator('tbody tr').first().textContent()).includes('DEMOA2, DEMOCLON'));
  await frame.getByText('Source workload evidence',{exact:true}).click();
  assert.ok((await frame.locator('details[open]').last().textContent()).includes('BATCH'));
  for (const name of ['lpar-clone.csv','lpar-clone-input.json','lpar-clone.json']) {
    const [download] = await Promise.all([
      page.waitForEvent('download',{timeout:10000}), frame.locator(`a[download="${name}"]`).click()
    ]);
    assert.equal(download.suggestedFilename(),name);
    assert.deepEqual(readFileSync(await download.path()),execFileSync('unzip',['-p',archive,name]));
  }
}

(async()=>{
  const temp=mkdtempSync(join(tmpdir(),'lpar-clone-hosted-'));
  const input=suffix=>join(temp,'lpar-migration-'+suffix);
  const archive=join(temp,'report.zip');
  const plan=join(project,'examples','lpar-clone-plan.json');
  let server,browser;
  try {
    execFileSync('python3',['examples/make_lpar_migration.py',temp],{cwd:project});
    execFileSync('python3',['cost_analyzer.py',input('capture.rdw'),'--model',input('model.json'),'--map',input('sid-map.csv'),
      '--lpar-clone',plan,'--out',archive],{cwd:project});
    server=spawn('python3',['-m','http.server','0','--bind','127.0.0.1'],{cwd:project,env:{...process.env,PYTHONUNBUFFERED:'1'}});
    const port=await new Promise((resolve,reject)=>{
      const timeout=setTimeout(()=>reject(new Error('Cannot start local report server')),8000);
      server.stdout.on('data',data=>{
        const match=String(data).match(/port ([0-9]+)/);
        if(match){clearTimeout(timeout);resolve(match[1]);}
      });
      server.on('error',reject);
    });
    browser=await chromium.launch({executablePath:process.env.COST_ANALYZER_LPAR_CLONE_CHROMIUM,
      headless:true,args:['--no-proxy-server']});
    const page=await browser.newPage({acceptDownloads:true});
    const origin='http://127.0.0.1:'+port;
    await page.goto(origin+'/SMF-Workbench.html');
    await page.locator('#files').setInputFiles(input('capture.rdw'));
    await page.locator('#results').waitFor({state:'visible'});
    await page.locator('#advanced > summary').click();
    await page.locator('#model').setInputFiles(input('model.json'));
    await page.locator('#full-form input[name="mapping"]').setInputFiles(input('sid-map.csv'));
    await page.locator('#full-form input[name="lpar_clone"]').setInputFiles(plan);
    await page.locator('#run-full').click();
    await page.locator('#full-links iframe[data-loaded="summary.html"]').waitFor({timeout:45000});
    const frame=page.frameLocator('#full-links iframe');
    await frame.locator('a[href="lpar-clone.html"]').click();
    await page.locator('#full-links iframe[data-loaded="lpar-clone.html"]').waitFor();
    await verify(page,frame,archive);
    const [zip]=await Promise.all([page.waitForEvent('download',{timeout:10000}),page.locator('#full-links a[download="report.zip"]').click()]);
    assert.deepEqual(execFileSync('unzip',['-p',await zip.path(),'lpar-clone.json']),
      execFileSync('unzip',['-p',archive,'lpar-clone.json']));
    // Feed the checked-in standalone HTML and block all external resources.
    const standalone='https://portable.example.invalid/Start.html';
    await page.route('**/*',route=>route.request().url()===standalone
      ? route.fulfill({body:readFileSync(join(project,'Start.html')),contentType:'text/html'})
      : route.abort());
    await page.goto(standalone+'#lpar-clone-lpar-clone');
    await verify(page,page.frameLocator('#lpar-clone-lpar-clone'),archive);
    console.log('Hosted and portable whole-LPAR clone reports, scoped details and exact CLI-equivalent downloads verified.');
  } finally {
    await browser?.close();
    server?.kill();
    rmSync(temp,{recursive:true,force:true});
  }
})().catch(error=>{console.error(error);process.exitCode=1;});
