/* Hosted Workbench and offline demonstration using actual Chromium downloads. */
const assert = require('node:assert/strict');
const {mkdtempSync, readFileSync, rmSync} = require('node:fs');
const {spawn, execFileSync} = require('node:child_process');
const {tmpdir} = require('node:os');
const {join, resolve} = require('node:path');
const {chromium} = require('playwright');

const project = resolve(__dirname, '..');
const product = 'DEMO <REGISTERED>';
const columnValues = (frame, id, position) => frame.locator(`#${id} tbody td:nth-child(${position})`).allTextContents();

async function exportCsv(page, control, filename, expected) {
  const [download] = await Promise.all([
    page.waitForEvent('download', {timeout:10000}), control.click()
  ]);
  assert.equal(download.suggestedFilename(), filename);
  assert.deepEqual(readFileSync(await download.path()), expected);
}

async function verify(page, frame, expected, unclassified=false) {
  await frame.locator('a[href="#workload-job-drilldown"]').click();
  assert.equal(await frame.locator('#workload-job-drilldown').evaluate(section => section === section.ownerDocument.activeElement), true);
  const choice = frame.locator('#workload-job-choice');
  const table = 'workload-matched-jobs';
  await choice.waitFor();
  assert.deepEqual(await choice.locator('option').allTextContents(), ['BATCH · POLICY · PLEX','ONLINE · POLICY · PLEX']);
  if (unclassified) {
    assert.deepEqual(await columnValues(frame, table, 1), []);
    assert.equal(await frame.locator('#workload-job-download').isDisabled(), true);
    assert.match(await frame.locator('#workload-job-drilldown').textContent(), /No run-to-workload map was supplied/);
    assert.match(await frame.locator('#workload-job-coverage tbody tr').last().textContent(), /1297 · 23/);
    return;
  }
  assert.deepEqual(await columnValues(frame, table, 1), ['BATCH001','BATCH001','BATCH001','CROSSJOB','CROSSJOB']);
  assert.deepEqual(await columnValues(frame, table, 11), ['0','0','80','4','8']);
  await exportCsv(page, frame.locator('#workload-job-download'), 'workload-peak-jobs.csv', expected.batchJobs);
  await exportCsv(page, frame.locator('#workload-coverage-download'), 'workload-peak-coverage.csv', expected.batchCoverage);
  await choice.selectOption('1');
  assert.deepEqual(await columnValues(frame, table, 1), ['ONLINE01','ONLINE01','ONLINE01','ONLINE01','BATCH001']);
  assert.deepEqual(await columnValues(frame, table, 3), Array(4).fill('2025-01-10T08:00:00').concat('2025-01-10T11:00:00'));
  await exportCsv(page, frame.locator('#workload-job-download'), 'workload-peak-jobs.csv', expected.onlineJobs);
  await frame.locator('#product-ranking input[type="checkbox"]').uncheck();
  assert.deepEqual(await columnValues(frame, table, 1), []);
  assert.equal(await frame.locator('#workload-coverage-download').isDisabled(), true);
}

(async () => {
  const work = mkdtempSync(join(tmpdir(), 'workload-peak-jobs-hosted-'));
  const path = name => join(work, name);
  const extract = (zip, name) => execFileSync('unzip',['-p',zip,name]);
  let server, browser;
  try {
    execFileSync('python3', ['examples/make_workload_peak_jobs.py',work], {cwd:project});
    const report = path('report.zip');
    execFileSync('python3',['cost_analyzer.py',path('workload-peak-jobs.rdw'),'--model',path('config.json'),
      '--map',path('map.csv'),'--peak-jobs','--workload-rollup','--workload-job-map',path('workload-job-map.csv'),
      '--out',report], {cwd:project});
    const window = JSON.parse(extract(report,'product-job-windows.json')).find(row => row.product === product);
    const names = JSON.parse(extract(report,window.json)).workload_jobs.exports;
    const filter = (name, workload) => execFileSync('python3',['-c',`
import csv, io, sys, zipfile
with zipfile.ZipFile(sys.argv[1]) as source:
    entries = csv.DictReader(io.StringIO(source.read(sys.argv[2]).decode('utf-8-sig'), newline=''))
    sink = io.StringIO(newline='')
    writer = csv.DictWriter(sink, entries.fieldnames, quoting=csv.QUOTE_ALL)
    writer.writeheader()
    writer.writerows(row for row in entries if row['workload'] == sys.argv[3])
    sys.stdout.buffer.write(sink.getvalue().encode('utf-8-sig'))
`,report,name,workload]);
    const expected = {batchJobs:filter(names.jobs,'BATCH'), batchCoverage:filter(names.coverage,'BATCH'),
                      onlineJobs:filter(names.jobs,'ONLINE')};
    server = spawn('python3',['-m','http.server','0','--bind','127.0.0.1'], {
      cwd:project, env:{...process.env,PYTHONUNBUFFERED:'1'}
    });
    const port = await new Promise((resolve,reject) => {
      const timeout=setTimeout(() => reject(new Error('Local HTTP server did not start')),8000);
      server.stdout.on('data',bytes => {
        const match=String(bytes).match(/port ([0-9]+)/);
        if (match) { clearTimeout(timeout); resolve(match[1]); }
      });
      server.on('error', reject);
    });
    browser = await chromium.launch({executablePath:process.env.COST_ANALYZER_WLM_JOBS_CHROMIUM,
      headless:true,args:['--no-proxy-server']});
    const page = await browser.newPage({acceptDownloads:true});
    const origin = 'http://127.0.0.1:'+port;
    await page.goto(origin+'/SMF-Workbench.html');
    await page.locator('#files').setInputFiles(path('workload-peak-jobs.rdw'));
    await page.locator('#results').waitFor({state:'visible'});
    await page.locator('#advanced > summary').click();
    await page.locator('#model').setInputFiles(path('config.json'));
    await page.locator('#full-form input[name="mapping"]').setInputFiles(path('map.csv'));
    await page.locator('#full-form input[name="job_windows"]').check();
    await page.locator('#full-form input[name="workload_rollup"]').check();
    const map = page.locator('#full-form input[name="workload_job_map"]');
    const frame = page.frameLocator('#full-links iframe');
    for (const unclassified of [false,true]) {
      await map.setInputFiles(unclassified ? [] : path('workload-job-map.csv'));
      await page.locator('#run-full').click();
      await page.locator('#full-links iframe[data-loaded="summary.html"]').waitFor({timeout:45000});
      await frame.locator(`a[href="${window.html}"]`).click();
      await page.locator(`#full-links iframe[data-loaded="${window.html}"]`).waitFor();
      await verify(page,frame,expected,unclassified);
      if (!unclassified) {
        const [archive] = await Promise.all([page.waitForEvent('download',{timeout:10000}),
          page.locator('#full-links a[download="report.zip"]').click()]);
        for (const name of [names.jobs,names.coverage]) {
          assert.deepEqual(extract(await archive.path(),name), extract(report,name));
        }
      }
    }
    const id = 'workload-jobs-' + window.html.slice(0,-5);
    await page.goto(origin+'/Start.html#'+id);
    await verify(page,page.frameLocator('#'+id),expected);
    console.log('Hosted and portable workload choices, unclassified capture, LPAR filtering, and CLI-equivalent CSV downloads passed.');
  } finally {
    await browser?.close();
    server?.kill();
    rmSync(work,{recursive:true,force:true});
  }
})().catch(error => {console.error(error); process.exitCode=1;});
