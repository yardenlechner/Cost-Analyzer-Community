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
      const [response] = await Promise.all([
        page.waitForResponse(r => r.url() === path && r.request().method() === 'POST'),
        at('#history-submit').click()
      ]);
      assert.equal(response.status(), 202, await response.text());
      await jobs.nth(previous).waitFor();
      await at('#history-jobs [data-status=running]').waitFor({state: 'detached'});
      assert.equal(await jobs.first().getAttribute('data-status'), 'complete', await jobs.first().innerText());
      return complete.first();
    }
    await at('main button.primary[data-act="nav:history"]').filter({hasText: 'Load SMF files'}).click();
    await at('#history-empty').waitFor();
    await test({at, analyze, history});
    assert.deepEqual(errors, []);
  } finally {
    if (page) await page.close();
    if (server.kill('SIGINT')) await once(server, 'exit');
  }
}

(async () => {
  const trial = mkdtempSync(join(tmpdir(), 'unified-history-'));
  let browser;
  try {
    browser = await chromium.launch({executablePath: process.env.COST_ANALYZER_TEST_BROWSER,
      headless: true, args: ['--no-proxy-server']});
    const capture = join(project, 'examples', 'committee.rdw');
    await session(browser, join(trial, 'mixed'), async ({at, analyze, history}) => {
      const first = await analyze(capture);
      await first.locator('summary').filter({hasText: 'Imported files and members'}).click();
      assert.match(await first.locator('.history-member').innerText(), /SMF 72-3 · Observed 96.*Decoded 96.*Newly stored 96/s);
      await first.locator('[data-open=overview]').click();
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
      await history();
      await at('#history-jobs [data-status=complete]').first().waitFor();
      const saved = await analyze();
      await saved.locator('[data-open=overview]').click();
      await at('main [data-act=registrations]').click();
      await rows.first().filter({hasText: 'DM000001'}).waitFor();
    });

    await session(browser, join(trial, 'capacity'), async ({at, analyze}) => {
      const result = await analyze(join(project, 'examples', 'synthetic70.rdw'));
      await result.locator('[data-open=overview]').click();
      await at('main [data-act="nav:workloads"]').click();
      const panel = at('#history-activity-panel');
      assert.match(await panel.innerText(), /No SMF 72-3 records.*Import.*72-3/s);
      assert.equal(await panel.locator('tbody tr').count(), 0);
    });
    const only = join(trial, 'workloads.rdw');
    execFileSync(python, ['-c', `
from pathlib import Path
import sys
from smf70 import iter_records
with open(sys.argv[1], "rb") as stream:
    Path(sys.argv[2]).write_bytes(b"".join(r for r in iter_records(stream) if r[5] == 72))
`, capture, only], {cwd: project});
    await session(browser, join(trial, 'workloads'), async ({at, analyze}) => {
      const job = await analyze(only);
      assert.equal(await job.locator('[data-open=overview], [data-open=trends]').count(), 0);
      await job.locator('[data-open=activity]').click();
      const detail = at('#history-detail');
      await detail.waitFor();
      assert.match(await detail.innerText(), /No usable SMF 70-1/);
      assert.match(await detail.locator('tbody').innerText(), /BATCH/);
      await detail.locator('[data-family=jobs]').click();
      assert.match(await detail.innerText(), /No SMF 30/);
      await at('#history-close').click();
      assert.ok(await detail.isHidden());
    });
    const events = join(trial, 'events.rdw');
    execFileSync(python, ['-c', `
from pathlib import Path
import sys
from test_history_terminations import ending
Path(sys.argv[1]).write_bytes(ending(4, 8) + ending(5, 9))
`, events], {cwd: project});
    await session(browser, join(trial, 'terminations'), async ({at, analyze}) => {
      const job = await analyze(events);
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
    console.log('Unified History passed peak, GP, filters, saved query, WLM-only and termination-only cases.');
  } finally {
    if (browser) await browser.close();
    rmSync(trial, {recursive: true, force: true});
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
