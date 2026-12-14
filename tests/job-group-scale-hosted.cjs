/* Upload a scale plan to hosted Pyodide, download exact reports, and reopen the plan. */
const assert = require('node:assert/strict');
const {mkdtempSync, readFileSync, rmSync} = require('node:fs');
const {spawn, execFileSync} = require('node:child_process');
const {tmpdir} = require('node:os');
const {join, resolve} = require('node:path');
const {chromium} = require('playwright');

const root = resolve(__dirname, '..');
const fixture = suffix => join(root, 'examples', 'job-group-' + suffix);
const name = 'job-group-plan';
const plan = name + '-input.json';
const csv = name + '.csv';
const result = name + '.json';

async function download(page, link, name) {
  const pending = page.waitForEvent('download', {timeout:8000});
  await link.click();
  const file = await pending;
  assert.equal(file.suggestedFilename(), name);
  return file.path();
}

async function verifyPlan(page, frame, expected) {
  await frame.getByRole('heading', {name:'Job/STC group scale', exact:true}).waitFor();
  assert.match(await frame.locator('#scale-status').textContent(), /40 to 20 million SU/);
  assert.match(await frame.getByRole('heading', {level:2}).textContent(), /DEMOA1 × 0.5/);
  const rows = frame.getByRole('table', {name:'Modeled four-hour GP peaks'}).locator('tbody tr');
  assert.match(await rows.nth(0).textContent(), /DEMOA1.*110.*105/);
  assert.match(await rows.nth(1).textContent(), /DEMOA2.*80.*80/);
  assert.match(await rows.nth(2).textContent(), /CPC.*190.*185/);
  assert.match(await frame.getByText(/No charges are evaluated/).textContent(), /captured-GP scenarios/);
  for (const file of [csv, plan]) {
    assert.deepEqual(readFileSync(await download(page, frame.locator(`a[download="${file}"]`), file)), expected[file]);
  }
}

(async () => {
  const work = mkdtempSync(join(tmpdir(), 'job-group-scale-hosted-'));
  let server, browser;
  try {
    const zip = join(work, 'cli.zip');
    execFileSync('python3', ['cost_analyzer.py', fixture('capture.rdw'), '--model', fixture('model.json'),
      '--map', fixture('sid-map.csv'), '--workload-job-map', fixture('workload-map.csv'),
      '--job-group-plan', fixture('scale.json'), '--show-prices', '--out', zip], {cwd:root});
    const unzip = (zip, member) => execFileSync('unzip', ['-p', zip, member]);
    const expected = Object.fromEntries([csv, plan, result].map(file => [file, unzip(zip, file)]));
    server = spawn('python3', ['-m', 'http.server', '0', '--bind', '127.0.0.1'], {
      cwd:root, env:{...process.env, PYTHONUNBUFFERED:'1'}
    });
    const port = await new Promise((resolve, reject) => {
      const timeout = setTimeout(() => reject(new Error('Local HTTP server did not start')), 8000);
      server.stdout.on('data', chunk => {
        const match = String(chunk).match(/port ([0-9]+)/);
        if (match) { clearTimeout(timeout); resolve(match[1]); }
      });
      server.on('error', reject);
    });
    const origin = 'http://127.0.0.1:' + port;
    browser = await chromium.launch({executablePath:process.env.COST_ANALYZER_JOB_SCALE_CHROMIUM,
      headless:true, args:['--no-proxy-server']});
    const page = await browser.newPage({acceptDownloads:true});
    await page.goto(origin + '/SMF-Workbench.html');
    await page.locator('#files').setInputFiles(fixture('capture.rdw'));
    await page.locator('#results').waitFor({state:'visible'});
    await page.locator('#advanced > summary').click();
    for (const [field, suffix] of [['model','model.json'], ['mapping','sid-map.csv'], ['workload_job_map','workload-map.csv']]) {
      await page.locator(`input[name="${field}"]`).setInputFiles(fixture(suffix));
    }
    const frame = page.frameLocator('#full-links iframe');
    for (const input of [fixture('scale.json'), {name:plan, mimeType:'application/json', buffer:expected[plan]}]) {
      await page.locator('input[name="job_group_plan"]').setInputFiles(input);
      await page.locator('#run-full').click();
      await page.locator('#full-links iframe[data-loaded="summary.html"]').waitFor({timeout:45000});
      await frame.getByRole('link', {name:/Job\/STC group scale/}).click();
      await page.locator(`#full-links iframe[data-loaded="${name}.html"]`).waitFor();
      await verifyPlan(page, frame, expected);
      const hosted = await download(page, page.locator('#full-links a[download="report.zip"]'), 'report.zip');
      for (const file of [csv, plan, result]) assert.deepEqual(unzip(hosted, file), expected[file]);
    }
    await page.goto(origin + '/Start.html#job-scale-summary');
    await page.frameLocator('#job-scale-summary').getByRole('link', {name:/Job\/STC group scale/}).click();
    await verifyPlan(page, page.frameLocator('#job-scale-job-group-plan'), expected);
    console.log('CLI, hosted upload, bound replay and offline reports match, including actual browser downloads.');
  } finally {
    await browser?.close();
    server?.kill();
    rmSync(work, {recursive:true, force:true});
  }
})().catch(error => {console.error(error);process.exitCode = 1;});
