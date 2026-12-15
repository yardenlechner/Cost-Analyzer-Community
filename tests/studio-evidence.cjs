/* Exercise local Studio ZIP projections independently of Workbench reporting. */
const openTool = require('./studio-navigation.cjs');
const assert = require('node:assert/strict');
const {execFileSync, spawn} = require('node:child_process');
const {mkdtempSync, readFileSync, rmSync} = require('node:fs');
const {tmpdir} = require('node:os');
const {join, resolve} = require('node:path');
const {chromium} = require('playwright');

const project = resolve(__dirname, '..');
const python = process.env.COST_ANALYZER_TEST_PYTHON || 'python3';
const run = (...args) => execFileSync(python, args, {cwd: project});
const root = mkdtempSync(join(tmpdir(), 'studio-evidence-'));
const file = name => join(root, name);

(async () => {
  let browser, server;
  try {
    const site = file('hosted');
    run('webapp/build.py', '--mode', 'hosted', '--out', site);
    server = spawn(python, ['-u', '-m', 'http.server', '0', '--bind', '127.0.0.1', '--directory', site]);
    const port = await new Promise((done, reject) => {
      const timer = setTimeout(() => reject(new Error('Hosted test server did not start')), 10000);
      server.stdout.on('data', bytes => {
        const match = String(bytes).match(/port (\d+)/);
        if (match) { clearTimeout(timer); done(match[1]); }
      });
      server.on('error', error => { clearTimeout(timer); reject(error); });
    });
    const origin = 'http://127.0.0.1:' + port;
    browser = await chromium.launch({executablePath: process.env.COST_ANALYZER_TEST_BROWSER,
      headless: true, args: ['--no-proxy-server']});
    const desktop = {width: 1440, height: 960};
    const page = await browser.newPage({viewport: desktop});
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.context().route('**/*', route => {
      const request = route.request(), url = new URL(request.url());
      if (url.origin === origin && request.method() === 'GET' && !url.search && !request.postData())
        return route.continue();
      errors.push(request.method() + ' ' + request.url());
      return route.abort();
    });
    const at = selector => page.locator('#studio-ui').locator(selector);
    const click = action => at('[data-act="' + action + '"]:visible').first().click();
    const text = () => at('main').innerText();
    const fits = async () => {
      await page.evaluate(() => document.fonts.ready);
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
        'Horizontal overflow at ' + page.viewportSize().width);
    };
    const gp = run('cost_analyzer.py', 'examples/gp-control.rdw', '--model', 'examples/committee-model.json',
      '--map', 'examples/committee-job-map.csv', '--peak-jobs', '--derive-profiles', '--cap', 'examples/defined-capacity.json',
      '--contract', 'examples/demo-contract.json', '--budget', 'examples/demo-budget.csv', '--show-prices',
      '--label', 'Synthetic demo', '--out', file('gp.zip'));
    assert.equal(JSON.parse(gp).records_read, 200);
    run('examples/make_workload_peak_jobs.py', root);
    run('cost_analyzer.py', file('workload-peak-jobs.rdw'), '--model', file('config.json'), '--map', file('map.csv'),
      '--peak-jobs', '--workload-rollup', '--workload-job-map', file('workload-job-map.csv'),
      '--job-hour', '2025-01-10T10:00:00', '--out', file('wlm.zip'));
    run('cost_analyzer.py', 'examples/synthetic70.rdw', 'examples/evidence89.rdw', '--model', 'examples/mvm-model.json',
      '--map', 'examples/synthetic70-map.csv', '--contract', 'samples/demo-contract.json', '--budget', 'samples/demo-budget.csv',
      '--contract-product-costs', 'examples/demo-contract-product-costs.csv', '--show-prices', '--out', file('billing.zip'));
    run('-c', `
import sys,zipfile,json
from pathlib import Path
root=Path(sys.argv[1])
def rewrite(src,target,changes):
    with zipfile.ZipFile(root/src) as z, zipfile.ZipFile(root/target,'w') as out:
        for name in z.namelist():
            value=z.read(name)
            out.writestr(name,changes[name](value) if name in changes else value)
        out.writestr("untrusted.html","<script>window.top.hacked=true</script>")
def stale(b):
    w=json.loads(b)
    w["accounting"]["hours"][3]="2026-01-01T11:00:00"
    return json.dumps(w)
def corrupt(b):
    m=json.loads(b)
    m["months"][0]["products"][1]["amount"]="250"
    return json.dumps(m)
rewrite("wlm.zip","stale.zip",{"product-jobs-2.json":stale,"workload-rollup.json":lambda b:b"{"})
rewrite("billing.zip","baditems.zip",{"contract-product-costs.json":corrupt})
rewrite("billing.zip","hidden.zip",{"summary.html":lambda b:b.replace(b'"prices":true', b'"prices":false').replace(b'"prices": true', b'"prices": false')})
rewrite("billing.zip","inert.zip",{"contract.json":lambda b:b.replace(b"Production", b"<img src=x onerror=alert(1)>"),
    "summary.html":lambda b:b + b"<script>window.top.hacked=true</script>"})
`, root);
    await page.goto(origin + '/');
    const open = async (name, activity = false, billing = false) => {
      await click('import');
      assert.equal(await at('#includeBilling').isChecked(), false);
      assert.equal(await at('#includeActivity').isChecked(), false);
      if (activity) await at('#includeActivity').check();
      if (billing) await at('#includeBilling').check();
      await at('#file').setInputFiles(file(name));
      await at('#box').waitFor({state: 'hidden', timeout: 10000});
      assert.ok((await text()).includes(name));
    };
    const select = (id, label) => at('#' + id).selectOption({label});
    const checkRetained = async () => {
      await click('nav:results');
      await page.locator('#source-detail').waitFor();
      for (const id of ['#source-detail', '#overview-pricing-note'])
        assert.match(await page.locator(id).textContent(), /Analysis results show usage only.*Studio retains any optional evidence/);
    };
    await click('nav:workloads');
    assert.match(await text(), /Illustrative workload mix/);
    await open('gp.zip');
    assert.match(await text(), /Job\/STC windows · Not loaded.*Contract · Not loaded/);
    await click('nav:costs');
    assert.doesNotMatch(await text(), /75 DEMO|Production/);
    await click('nav:results');
    await page.locator('#source-detail').waitFor();
    assert.equal(await page.locator('#source-detail').innerText(), 'Saved report · Usage only · No SMF reprocessing');
    await page.locator('#rail .navbtn[data-act="nav:overview"]').click();
    await open('gp.zip', true);
    assert.match(await text(), /Hourly WLM · Missing.*WLM inventory · Available.*Contract · Not loaded/);
    await click('nav:workloads');
    assert.match(await text(), /Entire capture.*96 records.*BATCH\s+service\s+PLEX\s+POLICY\s+32.*OVERLAP\s+report/s);
    await click('nav:jobs');
    await at('main button').filter({hasText: 'DEMO-REGISTERED'}).click();
    assert.match(await text(), /BATCH001\s+800\s+0\s+JOB00001/);
    await open('wlm.zip', true);
    await click('nav:capacity');
    await select('scope', 'DEMO <REGISTERED>');
    const hour = '2025-01-10T11:00:00';
    await at('#hour').selectOption(hour);
    for (const view of ['workloads','jobs','costs','capacity']) {
      await click('nav:' + view);
      assert.equal(await at('#hour').inputValue(), hour);
      assert.equal(await at('#scope option:checked').innerText(), 'DEMO <REGISTERED>');
      assert.match(await at('#evidenceLpar option:checked').innerText(), /DEMOA1/);
      if (view === 'workloads') assert.match(await text(), /BATCH\s+800\s+DEMOA1\s+2025-01-10 09:00\s+PLEX\s+POLICY/);
      if (view === 'jobs') {
        assert.match(await text(), /08:00 to 2025-01-10 12:00 exclusive.*CROSSJOB\s+60\s+20\s+JOB00003.*BATCH/s);
        await at('main details summary').click();
        assert.match(await text(), /CROSSJOB.*30 \/ 10\s+60 \/ 20/s);
        await at('#jobFilter').selectOption('STC');
        assert.match(await text(), /ONLINE01.*STC00002/s);
        assert.doesNotMatch(await text(), /CROSSJOB/);
        await at('#jobFilter').selectOption('JOB');
        assert.match(await text(), /CROSSJOB/);
        assert.doesNotMatch(await text(), /ONLINE01/);
        await page.setViewportSize({width: 390, height: 844});
        await fits();
        await page.setViewportSize(desktop);
      }
    }
    for (const view of ['capacity', 'workloads', 'jobs', 'costs']) {
      await click('nav:' + view);
      await at('main [data-act="nav:scenarios"]').filter({hasText: 'Optimization'}).click();
      assert.equal(await at('#scenarioPart option:checked').innerText(), 'DEMOA1');
      await at('#scenarioPart').selectOption({label: 'DEMOA2'});
    }
    await click('nav:capacity');
    await checkRetained();
    await click('nav:capacity');
    await at('#hour').selectOption('2025-01-10T14:00:00');
    await click('nav:jobs');
    assert.match(await text(), /No window for this selection/);
    assert.doesNotMatch(await text(), /CROSSJOB/);
    await click('nav:workloads');
    await select('scope', 'B-ONLY');
    await at('#hour').selectOption('2025-01-10T13:00:00');
    assert.match(await text(), /roster changed/);
    await click('nav:jobs');
    await select('scope', 'DEMO-DECLARED');
    await at('#hour').selectOption('2025-01-10T10:00:00');
    assert.match(await text(), /07:00 to 2025-01-10 11:00 exclusive/);
    await open('stale.zip', true);
    assert.match(await text(), /Hourly WLM · Invalid or inconsistent.*Job\/STC windows · Invalid or inconsistent/);
    await click('nav:jobs');
    assert.doesNotMatch(await text(), /CROSSJOB/);

    await open('billing.zip', false, true);
    await click('nav:costs');
    assert.match(await text(), /Actual.*75 DEMO.*reconciled.*DEMO-DB\s+Actual\s+50 DEMO.*DEMO-OS\s+Actual\s+25 DEMO/s);
    await at('#evidenceBilling').selectOption('2025-04');
    assert.equal(await at('#month').inputValue(), '2025-01');
    assert.match(await text(), /Supplied projection.*80 DEMO.*5 DEMO.*partial.*60 DEMO.*20 DEMO.*not itemized/s);
    await at('#evidenceBilling').selectOption('2025-05');
    assert.match(await text(), /unknown components.*unknown amount/s);
    await at('#evidenceBilling').selectOption('2025-06');
    assert.match(await text(), /over itemized.*-1 DEMO/s);
    await checkRetained();
    await openTool(page, 'reports');
    const [download] = await Promise.all([page.waitForEvent('download'), page.locator('#usage-download').click()]);
    await download.saveAs(file('usage.json'));
    assert.doesNotMatch(readFileSync(file('usage.json'),'utf8'), /contract|DEMO-DB|Production|price|charge|jobs|workload/i);
    await click('nav:costs');
    await at('main #evidenceBilling').waitFor({state: 'visible'});
    assert.match(await text(), /Production.*DEMO-DB/s);
    await open('baditems.zip', false, true);
    assert.match(await text(), /Contract · Available.*Product charges · Invalid or inconsistent/);
    await open('inert.zip', false, true);
    await click('nav:costs');
    assert.match(await text(), /<img src=x/);
    assert.equal(await at('main img').count(), 0);
    assert.equal(await page.evaluate(() => window.hacked), undefined);
    await open('hidden.zip', false, true);
    assert.match(await text(), /Amounts disabled in source/);
    await open('usage.json', true, true);
    await click('nav:costs');
    assert.match(await text(), /Usage only/);
    assert.doesNotMatch(await text(), /Production|DEMO-DB|75 DEMO/);
    await open('wlm.zip', true);
    await click('nav:data');
    await click('forget');
    assert.equal(await at('[data-act="source:3"]').count(), 0);
    assert.doesNotMatch(await text(), /wlm.zip|CROSSJOB|DEMOA1/);
    assert.deepEqual(errors, []);
    console.log('Studio evidence passed local ZIP, scoped WLM and jobs, billing, privacy, invalid sections and clearing.');
  } finally {
    await browser?.close();
    server?.kill();
    rmSync(root, {recursive: true, force: true});
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
