/* Replay one local Suite selection through genuine hosted Python and the offline demo. */
const assert = require('node:assert/strict');
const {chromium} = require('playwright');
const {spawn, execFileSync} = require('node:child_process');
const {mkdtempSync, readFileSync, writeFileSync, rmSync} = require('node:fs');
const {tmpdir} = require('node:os');
const {join, resolve} = require('node:path');

const root = resolve(__dirname, '..');
const report = 'job-stc-suites';
const selection = 'job-stc-suites-selection.json';
const label = 'Job/STC Suites';

(async () => {
  const work = mkdtempSync(join(tmpdir(), 'ca-job-suites-hosted-'));
  const env = {...process.env, PYTHONDONTWRITEBYTECODE:'1', TMPDIR:work};
  const local = name => join(work,name);
  const python = args => execFileSync('python3',args,{cwd:root,env});
  const member = (zip,name) => execFileSync('unzip',['-p',zip,name],{maxBuffer:16*1024*1024});
  let server,browser;
  try {
    python(['examples/make_monthly_job_peak_demo.py',work]);
    const capture = local('contributors-capture.rdw');
    const fixture = {model:local('contributors-model.json'), mapping:local('contributors-map.csv'),
      activity:local('contributors-activity.csv'), job_stc_suites:join(root,'examples',selection)};
    const expected = local('expected.zip');
    function cli(chosen,out) {
      python(['cost_analyzer.py',capture,'--model',fixture.model,'--map',fixture.mapping,'--activity',fixture.activity,
              '--peak-jobs','--job-stc-suites',chosen,'--out',out]);
    }
    cli(fixture.job_stc_suites,expected);
    server = spawn('python3',['-m','http.server','0','--bind','127.0.0.1'],{cwd:root,env:{...env,PYTHONUNBUFFERED:'1'}});
    const port = await new Promise((accept,reject) => {
      const timeout = setTimeout(() => reject(Error('HTTP server did not start')),8000);
      server.stdout.on('data',data => {
        const match=String(data).match(/port (\d+)/);
        if(match){clearTimeout(timeout);accept(match[1]);}
      });
      server.on('error',reject);
    });
    browser = await chromium.launch({executablePath:process.env.COST_ANALYZER_SUITES_CHROMIUM,headless:true,args:['--no-proxy-server']});
    const context = await browser.newContext({acceptDownloads:true}), page = await context.newPage();
    const frame = page.frameLocator('#full-links iframe');
    const input = n => page.locator(`#full-form input[name="${n}"]`);
    const outside = [];
    page.on('request', r => {
      const url = new URL(r.url());
      if (['http:', 'https:'].includes(url.protocol) && (url.origin !== `http://127.0.0.1:${port}` || r.method() !== 'GET')) {
        outside.push([r.method(), url.origin]);
      }
    });
    async function download(page,link,name) {
      const waiting = page.waitForEvent('download',{timeout:10000});
      await link.click();
      const artifact = await waiting;
      assert.equal(artifact.suggestedFilename(),name);
      return await artifact.path();
    }
    async function check(page,view,zip,counts) {
      await view.getByRole('heading',{name:label,exact:true}).waitFor();
      const rows = view.getByRole('table',{name:'Suite totals',exact:true}).locator('tbody tr');
      const vals=[];
      for (const row of await rows.all()) vals.push((await row.locator('td').allTextContents())[4]);
      assert.deepEqual(vals,counts);
      await view.getByText('Daily batch',{exact:true}).and(view.locator('summary')).click();
      assert.match(await view.getByRole('table',{name:'Declared runs and observed attribution'}).first().textContent(),/2024-02-01T17:00:00/);
      const residual = view.getByRole('table',{name:'Captured SMF 30 balance by LPAR'}).locator('tbody tr');
      assert.equal(await residual.nth(0).locator('td').nth(4).textContent(),'164');
      assert.equal(await residual.nth(2).locator('td').nth(4).textContent(),counts[2]==='—'?'72':'—');
      assert.match(await view.getByRole('heading',{name:'LPAR residual and measurement coverage'}).locator('..').textContent(),
                   /difference against all LPAR activity cannot be calculated/);
      for(const name of [report+'.csv',report+'.json',selection]) {
        assert.deepEqual(readFileSync(await download(page,view.locator(`a[download="${name}"]`),name)),member(zip,name));
      }
    }
    async function run() {
      const selector = '#full-links a[download="report.zip"]';
      const prev = await page.locator(selector).evaluateAll(nodes => nodes[0]?.getAttribute('href') ?? null);
      await page.locator('#run-full').click();
      await page.waitForFunction(([sel,old]) => {
        const url=document.querySelector(sel)?.getAttribute('href');return Boolean(url && url!==old);
      },[selector,prev],{timeout:90000});
      await page.locator('#full-links iframe[data-loaded="summary.html"]').waitFor();
      await frame.getByRole('link',{name:/^Job\/STC Suites/}).click();
      await page.locator(`#full-links iframe[data-loaded="${report}.html"]`).waitFor();
    }
    await page.goto(`http://127.0.0.1:${port}/SMF-Workbench.html`);
    await page.locator('#files').setInputFiles(capture);
    await page.locator('#results').waitFor({state:'visible'});
    await page.locator('#advanced > summary').click();
    for (const [field,file] of Object.entries(fixture)) await input(field).setInputFiles(file);
    await input('job_windows').check();
    await run();
    await check(page,frame,expected,['92','0','—']);
    const archive = await download(page,page.locator('#full-links a[download="report.zip"]'),'report.zip');
    for(const name of [report+'.csv',report+'.json',selection,'jobs.csv','capacity.json']) {
      assert.deepEqual(member(archive,name),member(expected,name));
    }
    const changed = JSON.parse(readFileSync(await download(page,frame.locator(`a[download="${selection}"]`),selection)));
    changed.suites[2].name = 'Restart';
    changed.suites[2].members[0].reader_start_local = '2024-02-01T23:00:00';
    changed.suites[2].members[0].evidence = 'Synthetic restart ticket';
    const chosen = local(selection), replay = local('replay.zip');
    writeFileSync(chosen,JSON.stringify(changed));
    cli(chosen,replay);
    await input('job_stc_suites').setInputFiles(chosen);
    await run();
    await check(page,frame,replay,['92','0','72']);
    assert.deepEqual(outside,[]);
    await context.setOffline(true);
    const offline = await context.newPage();
    await offline.setContent(readFileSync(join(root,'Start.html'),'utf8'),{waitUntil:'domcontentloaded'});
    await offline.locator(`nav a[href="#${report}"]`).click();
    const demo = offline.frameLocator('#'+report);
    await check(offline,demo,expected,['92','0','—']);
    await demo.getByRole('link',{name:'Monthly Job/STC peak windows'}).click();
    await offline.locator('#monthly-job-peak-comparison').waitFor({state:'visible'});
    console.log('Hosted and offline Suite totals, exact downloads, and same-name restart replay passed.');
  } finally {
    await browser?.close();
    server?.kill();
    rmSync(work,{recursive:true,force:true});
  }
})().catch(error => {console.error(error);process.exitCode=1;});
