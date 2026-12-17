/* Exercise automatic History through the signed-in Studio launcher. */
const assert = require('node:assert/strict');
const {execFileSync, spawn} = require('node:child_process');
const {once} = require('node:events');
const {mkdtempSync, rmSync} = require('node:fs');
const {tmpdir} = require('node:os');
const {join, resolve} = require('node:path');
const {chromium} = require('playwright');

const project = resolve(__dirname, '..');
const python = process.env.COST_ANALYZER_TEST_PYTHON || 'python3';

async function session(browser, store, test) {
  const server = spawn(python, [join(project, 'start.py'), '--port', '0', '--no-browser', '--store', store],
    {cwd: tmpdir(), stdio: ['ignore', 'pipe', 'inherit']});
  let page;
  try {
    const [origin, code] = await new Promise((done, reject) => {
      let output = '';
      const timer = setTimeout(() => reject(new Error('Native launcher did not start')), 15000);
      server.stdout.on('data', bytes => {
        output += bytes;
        const match = output.match(/(http:\/\/127\.0\.0\.1:\d+)[\r\n]+Access code: (\S+)[\r\n]/);
        if (match) { clearTimeout(timer); done(match.slice(1)); }
      });
      server.on('error', error => { clearTimeout(timer); reject(error); });
      server.on('exit', status => { clearTimeout(timer); reject(new Error('Launcher exited: ' + status)); });
    });
    page = await browser.newPage({viewport: {width: 1440, height: 960}});
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.goto(origin + '/');
    assert.equal(page.url(), origin + '/login');
    await page.getByLabel('Access code').fill(code);
    await page.getByRole('button', {name: 'Sign in'}).click();
    const at = selector => page.locator('#studio-ui').locator(selector);
    const history = () => at('#rail [data-act="nav:history"]').click();
    const jobs = at('#history-jobs [data-status]');
    const complete = at('#history-jobs [data-status=complete]');
    async function analyze(file) {
      const previous = await jobs.count();
      if (file) await at('#history-files').setInputFiles(file);
      else await at('#history-reuse').check();
      assert.equal(await at('#history-model').evaluate(input => input.files.length), 0);
      await at('#history-consent').check();
      const path = origin + '/api/history' + (file ? '' : '/query');
      const results = [];
      const capture = response => {
        if (response.url().startsWith(origin + '/api/history/') && response.url().endsWith('/capacity'))
          results.push(response);
      };
      page.on('response', capture);
      const [response] = await Promise.all([
        page.waitForResponse(r => r.url() === path && r.request().method() === 'POST'),
        at('#history-submit').click()
      ]);
      assert.equal(response.status(), 202, await response.text());
      await jobs.nth(previous).waitFor();
      await at('#history-jobs [data-status=running]').waitFor({state: 'detached'});
      assert.equal(await jobs.first().getAttribute('data-status'), 'complete', await jobs.first().innerText());
      await at('#history-load').filter({hasText: 'Workspace updated'}).waitFor();
      page.off('response', capture);
      assert.equal(results.length, 1, 'Expected one automatic workspace update');
      const job = complete.first();
      const id = await job.locator('[data-open]').first().getAttribute('data-id');
      assert.equal(results[0].url(), origin + '/api/history/' + id + '/capacity');
      return {job, report: await results[0].json()};
    }
    await at('main button.primary[data-act="nav:history"]').filter({hasText: 'Load SMF files'}).click();
    await at('#history-empty').waitFor();
    await test({at, analyze, history});
    assert.deepEqual(errors, []);
  } catch (error) {
    console.error('History test failed for', store);
    throw error;
  } finally {
    if (page) await page.close();
    if (server.kill('SIGINT')) await once(server, 'exit');
  }
}

const types = [30, 70, 72, 89];

// Build all transports from the same generated records in an isolated directory.
function fixtures(trial) {
  execFileSync(python, ['-c', `
from pathlib import Path
import gzip, sys
from test_intake_release import SOURCE, archive, frame, packed, records
from test_history_terminations import ending
base = Path(sys.argv[1])
rows = list(records(SOURCE.read_bytes()))
blocked = b"".join(frame(b"".join(rows[i:i+16])) for i in range(0, len(rows), 16))
for family in (30, 70, 72, 89):
    (base / f"{family}.smf").write_bytes(b"".join(r for r in rows if r[5] == family))
for name, data in (
    ("stripped", b"".join(r[4:] for r in rows)),
    ("bdw", blocked),
    ("zowe", b"".join((len(r)-4).to_bytes(4, "big") + r[4:] for r in rows)),
    ("zip", archive(b"".join(rows[:64]), b"".join(r[4:] for r in rows[64:]))),
    ("gzip", gzip.compress(blocked)),
    ("pack", packed(rows, 2)),
    ("spack", packed(rows, 5)),
    ("events", ending(4, 8) + ending(5, 9)),
):
    (base / f"{name}.smf").write_bytes(data)
`, trial], {cwd: project});
  return name => join(trial, name + '.smf');
}

// Use the normal navigation immediately after import. Opening a saved result
// first would mask a workspace still displaying the previous analysis.
async function checkWorkspace(at, selected) {
  const panel = at('#history-activity-panel');
  for (const [type, family, count, example] of [
    [30, 'jobs', 16, 'BATCH001'], [72, 'workloads', 24, 'BATCH'], [89, 'products', 2, 'DM000001']
  ]) {
    await at(`#rail [data-act="nav:${family}"]`).click();
    await panel.locator(`[data-family="${family}"][aria-pressed=true]`).waitFor();
    const rows = panel.locator('tbody tr');
    assert.equal(await rows.count(), selected.includes(type) ? count : 0, family);
    if (selected.includes(type)) assert.ok(await rows.filter({hasText: example}).count(), example);
  }
}

async function checkImport(context, files, selected) {
  const {report} = await context.analyze(files);
  assert.equal(report.hours?.length || 0, selected.includes(70) ? 8 : 0);
  assert.deepEqual(report.historyActivity.stages.map(row => row.type), selected);
  await checkWorkspace(context.at, selected);
  return report;
}

(async () => {
  const trial = mkdtempSync(join(tmpdir(), 'unified-history-'));
  let browser;
  try {
    browser = await chromium.launch({executablePath: process.env.COST_ANALYZER_TEST_BROWSER,
      headless: true, args: ['--no-proxy-server']});
    const capture = join(project, 'examples', 'committee.rdw');
    const file = fixtures(trial);
    let baseline;
    await session(browser, join(trial, 'mixed'), async ({at, analyze, history}) => {
      const {job: first, report} = await analyze(capture);
      baseline = report;
      assert.equal(report.hours.length, 8);
      await first.locator('summary').filter({hasText: 'Imported files and members'}).click();
      assert.match(await first.locator('.history-member').innerText(), /SMF 72-3 · Observed 96.*Decoded 96.*Newly stored 96/s);
      await at('#rail .navbtn[data-act="nav:overview"]').click();
      await at('main').filter({hasText: 'Captured activity'}).waitFor();
      const overview = await at('main').innerText();
      for (const count of ['96 SMF 72-3', '64 SMF 30-2/3', '8 SMF 89']) assert.ok(overview.includes(count), overview);
      await at('main [data-act="nav:workloads"]').click();
      const panel = at('#history-activity-panel');
      const rows = panel.locator('tbody tr');
      await rows.first().waitFor();
      assert.equal(await rows.count(), 24);
      await panel.locator('.history-stages summary').click();
      const stage = panel.locator('.history-stages .cluster').filter({hasText: 'SMF 72-3'});
      for (const label of ['Observed', 'Decoded', 'Stored', 'Selected', 'Displayed'])
        assert.ok((await stage.innerText()).includes(label + ' · 96'), await stage.innerText());
      await at('#activity-peak').click();
      assert.equal(await at('#activity-hour').inputValue(), '2025-01-10T12:00:00');
      assert.equal(await rows.count(), 3);
      await at('#activity-reset').click();
      await at('#activity-workload').selectOption('BATCH');
      assert.equal(await rows.count(), 8);
      await at('#activity-hour').selectOption('2025-01-10T08:00:00');
      assert.equal(await rows.count(), 1);
      assert.match(await rows.first().innerText(), /BATCH/);
      assert.equal((await rows.locator('[data-label="TCB SU"]').innerText()).replaceAll(',', ''), '8000');
      const gp = rows.locator('[data-label="GP seconds"]');
      assert.equal(await gp.innerText(), '0');
      await at('#activity-hour').selectOption('2025-01-10T10:00:00');
      assert.equal(await gp.innerText(), '800');
      await at('#activity-reset').click();
      await at('#activity-workload').selectOption('BATCH');
      const otherClass = await at('#activity-class_name').evaluate(el =>
        Array.from(el.options).find(o => o.value && o.value !== el.getRootNode().querySelector('[data-label=Class]').textContent).value);
      await at('#activity-class_name').selectOption(otherClass);
      assert.match(await panel.innerText(), /No SMF 72-3 groups match these filters. Reset filters/);
      await at('#activity-reset').click();
      await at('#activity-group').selectOption('workload');
      assert.equal(await rows.count(), 2);
      assert.doesNotMatch(await panel.locator('tbody').innerText(), /OVERLAP/);
      await panel.locator('[data-family=jobs]').click();
      await panel.locator('[data-label="CPU seconds"]').first().waitFor();
      assert.equal(await rows.count(), 16);
      assert.match(await rows.first().innerText(), /BATCH001/);
      assert.equal(await rows.first().locator('[data-label="CPU seconds"]').innerText(), '800');
      await panel.locator('[data-family=products]').click();
      assert.equal(await rows.count(), 2);
      assert.match(await rows.first().innerText(), /DM000001/);
      await at('#rail [data-act="nav:costs"]').click();
      assert.match(await at('main').innerText(), /SMF 89 · 8 observations.*DM000001/s);
      assert.doesNotMatch(await at('main').innerText(), /Load SMF files/);
      await at('main [data-act="nav:scenarios"]').first().click();
      assert.match(await at('#opt-shift').innerText(), /BATCH001/);
      assert.doesNotMatch(await at('#opt-shift').innerText(), /Analyze files/);
      await history();
      await at('#history-jobs [data-status=complete]').first().waitFor();
      const {report: saved} = await analyze();
      assert.deepEqual(saved.historyActivity, baseline.historyActivity);
      await at('#rail [data-act="nav:products"]').click();
      await rows.first().filter({hasText: 'DM000001'}).waitFor();
    });

    for (const form of ['bdw', 'stripped', 'zowe', 'zip', 'gzip', 'pack', 'spack']) {
      await session(browser, join(trial, form), async context => {
        const report = await checkImport(context, file(form), types);
        assert.deepEqual(report.hours, baseline.hours);
        assert.deepEqual(report.historyActivity, baseline.historyActivity);
      });
    }
    // All nonempty subsets, including the ninth delivery form (four separate files).
    for (let mask = 1; mask < 1 << types.length; mask++) {
      const selected = types.filter((_, i) => mask & (1 << i));
      await session(browser, join(trial, selected.join('-')), async context => {
        const report = await checkImport(context, selected.map(file), selected);
        if (selected.length === types.length) {
          assert.deepEqual(report.hours, baseline.hours);
          assert.deepEqual(report.historyActivity, baseline.historyActivity);
        }
        if (selected.length === 1 && selected[0] === 70) {
          await context.at('#rail [data-act="nav:workloads"]').click();
          assert.match(await context.at('#history-activity-panel').innerText(), /No SMF 72-3 records.*Import.*72-3/s);
        }
      });
    }
    await session(browser, join(trial, 'sequential'), async context => {
      const {at, history} = context;
      const complete = at('#history-jobs [data-status=complete]');
      const selected = [];
      for (const type of [70, 30, 72, 89]) {
        selected.push(type);
        await checkImport(context, file(type), [...selected].sort());
        await history();
        await complete.nth(selected.length - 1).waitFor();
      }
      for (const [index, expected] of [[3, [70]], [0, types]]) {
        await complete.nth(index).locator('[data-open=overview]').click();
        await at('main').filter({hasText: 'Captured activity'}).waitFor();
        await checkWorkspace(at, expected);
        await history();
        await complete.nth(3).waitFor();
      }
    });
    await session(browser, join(trial, 'workloads'), async ({at, analyze}) => {
      const {job} = await analyze(file(72));
      assert.equal(await job.locator('[data-open=trends]').count(), 0);
      await job.locator('[data-open=activity]').click();
      const detail = at('#history-detail');
      await detail.waitFor();
      assert.match(await detail.innerText(), /No usable SMF 70-1/);
      assert.match(await detail.locator('tbody').innerText(), /BATCH/);
      await detail.locator('[data-family=jobs]').click();
      assert.match(await detail.innerText(), /No SMF 30/);
      await at('#history-close').click();
      assert.ok(await detail.isHidden());
      await job.locator('[data-open=workspace]').click();
      await at('main').filter({hasText: 'Capacity unavailable'}).waitFor();
      await checkWorkspace(at, [72]);
    });
    await session(browser, join(trial, 'terminations'), async ({at, analyze}) => {
      const {job} = await analyze(file('events'));
      await job.locator('[data-open=activity]').click();
      const detail = at('#history-detail');
      await detail.locator('#show-terminations').click();
      const endings = detail.locator('#activity-terminations tbody tr');
      assert.equal(await endings.count(), 2);
      assert.match(await endings.first().innerText(), /STEP001.*30-4/);
      assert.match(await endings.last().innerText(), /JOB00001.*30-5/);
      assert.match(await detail.locator('[data-family=jobs]').innerText(), /0 CPU rows/);
      assert.equal(await detail.locator('[data-label="CPU seconds"]').count(), 0);
    });
    console.log('Unified History passed 9 delivery forms, 15 type combinations, sequential loads, saved results and activity checks.');
  } finally {
    if (browser) await browser.close();
    rmSync(trial, {recursive: true, force: true});
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
