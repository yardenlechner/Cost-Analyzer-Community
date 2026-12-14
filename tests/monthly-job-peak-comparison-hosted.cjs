/* Full analysis upload and offline demo, including replay of an alternative tied hour. */
const assert = require('node:assert/strict');
const {chromium} = require('playwright');
const {spawn, execFileSync} = require('node:child_process');
const {mkdtempSync, readFileSync, writeFileSync, rmSync} = require('node:fs');
const {tmpdir} = require('node:os');
const {join, resolve} = require('node:path');

const root = resolve(__dirname, '..');
const report = 'monthly-job-peak-comparison';
const selection = 'monthly-job-peak-selection.json';
const label = 'Monthly Job/STC peak window comparison';

(async () => {
  const work = mkdtempSync(join(tmpdir(), 'ca-jobs-hosted-'));
  const env = {...process.env, PYTHONDONTWRITEBYTECODE:'1', TMPDIR:work};
  const local = name => join(work, name);
  const python = args => execFileSync('python3', args, {cwd:root,env});
  const member = (zip,name) => execFileSync('unzip', ['-p',zip,name], {maxBuffer:16*1024*1024});
  let server, browser;
  try {
    python(['examples/make_monthly_job_peak_demo.py',work]);
    const capture = local('contributors-capture.rdw');
    const fixture = {
      model:local('contributors-model.json'), mapping:local('contributors-map.csv'), activity:local('contributors-activity.csv'),
      monthly_job_peak_comparison:join(root,'examples',selection)
    };
    function cli(chosen, out) {
      python(['cost_analyzer.py',capture,'--model',fixture.model,'--map',fixture.mapping,'--activity',fixture.activity,
        '--peak-jobs','--monthly-job-peak-comparison',chosen,'--out',out]);
    }
    const expected = local('expected.zip');
    cli(fixture.monthly_job_peak_comparison,expected);
    server = spawn('python3',['-m','http.server','0','--bind','127.0.0.1'],{cwd:root,env:{...env,PYTHONUNBUFFERED:'1'}});
    const port = await new Promise((accept,reject) => {
      const timeout = setTimeout(() => reject(Error('HTTP server did not start')),8000);
      server.stdout.on('data',data => {
        const match = String(data).match(/port (\d+)/);
        if (match) {clearTimeout(timeout);accept(match[1]);}
      });
      server.on('error',reject);
    });
    browser = await chromium.launch({executablePath:process.env.COST_ANALYZER_JOB_PEAK_CHROMIUM,headless:true,args:['--no-proxy-server']});
    const context = await browser.newContext({acceptDownloads:true}), page = await context.newPage();
    const frame = page.frameLocator('#full-links iframe');
    const input = name => page.locator(`#full-form input[name="${name}"]`);
    async function download(page, link, name) {
      const waiting = page.waitForEvent('download',{timeout:10000});
      await link.click();
      const artifact = await waiting;
      assert.equal(artifact.suggestedFilename(),name);
      return await artifact.path();
    }
    async function check(page, view, zip, amounts) {
      await view.getByRole('heading',{name:label,exact:true}).waitFor();
      const rows = view.getByRole('table',{name:/Observed window totals/}).locator('tbody tr');
      assert.deepEqual((await rows.first().locator('td').allTextContents()).filter((_,i) => [0,3,6,9].includes(i)),amounts);
      assert.match(await rows.nth(1).textContent(),/Incomplete or incompatible SMF 30 evidence/);
      assert.equal(await rows.nth(2).locator('td').nth(9).textContent(),'0');
      await view.locator('#reference details > summary').click();
      assert.match(await view.locator('#reference details tbody').textContent(),/2024-02-01T23:00:00/);
      for (const name of [report+'.csv',report+'.json',selection]) {
        assert.deepEqual(readFileSync(await download(page,view.locator(`a[download="${name}"]`),name)),member(zip,name));
      }
    }
    async function run() {
      const selector = '#full-links a[download="report.zip"]';
      const previous = await page.locator(selector).evaluateAll(nodes => nodes[0]?.getAttribute('href') ?? null);
      await page.locator('#run-full').click();
      await page.waitForFunction(([sel,prev]) => {
        const url=document.querySelector(sel)?.getAttribute('href'); return Boolean(url && url!==prev);
      },[selector,previous],{timeout:90000});
      await page.locator('#full-links iframe[data-loaded="summary.html"]').waitFor();
      await frame.locator('button[data-view="monthly"]').click();
      await frame.getByRole('link',{name:label}).click();
      await page.locator(`#full-links iframe[data-loaded="${report}.html"]`).waitFor();
    }
    await page.goto(`http://127.0.0.1:${port}/SMF-Workbench.html`);
    await page.locator('#files').setInputFiles(capture);
    await page.locator('#results').waitFor({state:'visible'});
    await page.locator('#advanced > summary').click();
    for (const [name,path] of Object.entries(fixture)) await input(name).setInputFiles(path);
    await input('job_windows').check();
    await run();
    await check(page,frame,expected,['ALPHA','164','78','-86']);
    const zip = await download(page,page.locator('#full-links a[download="report.zip"]'),'report.zip');
    for (const name of [report+'.csv',report+'.json',selection,'jobs.csv','capacity.json']) {
      assert.deepEqual(member(zip,name),member(expected,name));
    }
    await frame.locator('#job-peak-tie-controls > summary').click();
    await frame.getByLabel('Reference peak',{exact:true}).selectOption('2024-02-01T22:00:00');
    const next = readFileSync(await download(page,frame.locator('#job-peak-revised'),selection));
    assert.match(await frame.locator('#reference').textContent(),/peak candidate 100.0 MSU at 2024-02-01T23:00:00/);
    assert.equal(JSON.parse(next).reference_peak_hour,'2024-02-01T22:00:00');
    const chosen = local(selection), alternative = local('alternate.zip');
    writeFileSync(chosen,next);
    cli(chosen,alternative);
    await input('monthly_job_peak_comparison').setInputFiles(chosen);
    await run();
    const first = frame.getByRole('table',{name:/Observed window totals/}).locator('tbody tr').first();
    assert.deepEqual((await first.locator('td').allTextContents()).filter((_,i) => [0,3,6,9].includes(i)),['ALPHA','64','78','14']);
    assert.deepEqual(readFileSync(await download(page,frame.locator(`a[download="${report}.csv"]`),report+'.csv')),
                     member(alternative,report+'.csv'));

    await context.setOffline(true);
    const offline = await context.newPage();
    await offline.setContent(readFileSync(join(root,'Start.html'),'utf8'),{waitUntil:'domcontentloaded'});
    await offline.locator(`nav a[href="#${report}"]`).click();
    const demo = offline.frameLocator('#'+report);
    await check(offline,demo,expected,['ALPHA','164','78','-86']);
    await demo.getByRole('link',{name:'Capacity report'}).click();
    await offline.locator('#monthly-contributors-summary').waitFor({state:'visible'});
    console.log('Hosted Monthly Summary, tied-peak replay, exact exports and network-disabled Start.html passed.');
  } finally {
    await browser?.close();
    server?.kill();
    rmSync(work,{recursive:true,force:true});
  }
})().catch(error => {console.error(error);process.exitCode=1;});
