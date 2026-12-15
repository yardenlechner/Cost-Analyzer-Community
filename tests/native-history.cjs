/* Exercise durable Studio history through the signed-in source launcher. */
const assert = require('node:assert/strict');
const {execFileSync, spawn} = require('node:child_process');
const {once} = require('node:events');
const {mkdirSync, mkdtempSync, renameSync, rmSync, statSync, writeFileSync} = require('node:fs');
const {tmpdir} = require('node:os');
const {join, resolve} = require('node:path');
const {chromium} = require('playwright');

const project = resolve(__dirname, '..');
const python = process.env.COST_ANALYZER_TEST_PYTHON || 'python3';

function inputs(directory, fixture) {
  mkdirSync(directory);
  return JSON.parse(execFileSync(python, ['-c', `
import json, sys
from pathlib import Path
from examples.make_late_input_demo import write
from examples.benchmark_month_capture import make_inputs
directory = Path(sys.argv[1])
paths = write(directory) if sys.argv[2] == "late" else make_inputs(directory, 96, 34, 5, True)[:3]
if sys.argv[2] == "late":
    from smf70 import iter_records
    with paths[2].open("rb") as stream:
        records = list(iter_records(stream))
    parts = [directory / f"arrival-{i}.rdw" for i in range(2)]
    for i, part in enumerate(parts):
        part.write_bytes(b"".join(records[i::2]))
    paths[2].unlink()
    paths = (*paths[:2], parts, *paths[3:])
print(json.dumps(paths, default=str))
`, directory, fixture], {cwd: project}));
}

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
    async function submit({files, folder, model, mapping, activity, checkProgress = false}, expected = 'complete') {
      const previous = await jobs.count();
      if (folder) await at('#history-folder').setInputFiles(folder);
      else if (files) await at('#history-files').setInputFiles(files);
      else await at('#history-reuse').check();
      if (folder) assert.match(await at('#history-count').innerText(), /1 files? selected .*1 excluded from folder/);
      if (Array.isArray(files)) assert.match(await at('#history-count').innerText(), /2 files selected/);
      await at('#history-model').setInputFiles(model);
      if (mapping) await at('#history-mapping').setInputFiles(mapping);
      if (activity) await at('#history-activity').setInputFiles(activity);
      await at('#history-consent').check();
      const path = '/api/history' + (files || folder ? '' : '/query');
      const [response] = await Promise.all([
        page.waitForResponse(r => r.url() === origin + path && r.request().method() === 'POST', {timeout: 120000}),
        at('#history-submit').click(),
      ]);
      assert.equal(response.status(), 202);
      if (checkProgress) {
        // The local upload may finish between frames. The meter retains its final byte count.
        const upload = await at('#history-upload').evaluate(el => [el.value, el.max]);
        assert.ok(upload[0] > 0 && upload[0] <= upload[1] && upload[1] >= statSync(files).size);
        await at('#history-jobs [data-status=running] progress[aria-label=Processing]').waitFor();
      }
      await jobs.nth(previous).waitFor();
      await at('#history-jobs [data-status=running]').waitFor({state: 'detached', timeout: 120000});
      assert.equal(await jobs.first().getAttribute('data-status'), expected, await jobs.first().innerText());
    }
    async function trends(index, rows) {
      await complete.nth(index).locator('[data-open=trends]').click();
      for (const [date, peak, hours, coverage] of rows) {
        const row = at('.tr-table tr[data-start="' + date + 'T00:00:00"]');
        assert.equal((await row.locator('td').nth(1).innerText()).replaceAll(',', ''), String(peak));
        assert.equal(await row.locator('[data-label="Known hours"]').innerText(), hours);
        assert.equal(await row.locator('.tr-status').innerText(), coverage);
      }
      await history();
      await complete.first().waitFor();
    }
    await history();
    await test({at, complete, submit, trends});
    assert.deepEqual(errors, []);
  } finally {
    if (page) await page.close();
    if (server.kill('SIGINT')) await once(server, 'exit');
  }
}

(async () => {
  const trial = mkdtempSync(join(tmpdir(), 'native-history-'));
  let browser;
  try {
    browser = await chromium.launch({executablePath: process.env.COST_ANALYZER_TEST_BROWSER,
      headless: true, args: ['--no-proxy-server']});
    const store = join(trial, 'store');
    const [capture, partial, late, model, mapping, activity] = inputs(join(trial, 'inputs'), 'late');
    rmSync(capture);
    const folder = join(trial, 'baseline');
    mkdirSync(join(folder, 'daily'), {recursive: true});
    writeFileSync(join(folder, 'notes.txt'), 'Unrelated site notes');
    renameSync(partial, join(folder, 'daily', 'partial.rdw'));
    const before = [['2024-01-02', 11, '732 / 744', 'Partial'], ['2024-02-02', 120, '684 / 696', 'Partial']];
    const after = [['2024-01-02', 100, '744 / 744', 'Complete'], ['2024-02-02', 120, '696 / 696', 'Complete']];
    await session(browser, store, async ({at, submit, trends}) => {
      await at('#history-empty').waitFor();
      assert.equal(await at('#history-consent').isChecked(), false);
      assert.match(await at('.history-notice').innerText(), /even after you clear the tab/);
      await at('#rail [data-act=privacy]').click();
      assert.match(await at('#box').innerText(), /Clearing the tab leaves History intact/);
      await at('#box [data-act=close]').click();
      await submit({folder, model, mapping, activity});
      await trends(0, before);
    });
    rmSync(folder, {recursive: true});
    await session(browser, store, async ({at, complete, submit, trends}) => {
      await trends(0, before);
      const broken = join(trial, 'truncated.rdw');
      writeFileSync(broken, Buffer.from([0, 64, 0, 0, 1]));
      await submit({files: broken, model, mapping, activity}, 'failed');
      assert.match(await at('#history-jobs [data-status=failed]').innerText(), /Import failed/i);
      assert.equal(await complete.count(), 1);
      await submit({files: late, model, mapping, activity});
      assert.match(await complete.first().innerText(), /2 files .*192 records/);
      for (const part of late) rmSync(part);
      await trends(0, after);
      await trends(1, before);
      rmSync(mapping);
      await submit({model, activity});
      await trends(0, after);
      assert.equal(await complete.count(), 3);
      await at('#rail [data-act="nav:data"]').click();
      assert.match(await at('main').innerText(), /Saved History stays on disk/);
    });

    await session(browser, join(trial, 'scoped'), async ({complete, submit}) => {
      const model = join(trial, 'scoped.json');
      writeFileSync(model, JSON.stringify({start: '2025-01-10T08:00:00', end: '2025-01-10T12:00:00',
        interval_minutes: 15, cpcs: {'CPC-A': ['DEMOA1', 'DEMOA2']}}));
      await submit({files: join(project, 'examples', 'synthetic70.rdw'),
        mapping: join(project, 'examples', 'synthetic70-map.csv'), model});
      const text = await complete.first().innerText();
      assert.match(text, /16 outside model roster/);
      assert.match(text, /Peaks cover only the selected roster/);
      assert.doesNotMatch(text, /Automatic capacity analysis/);
    });

    const [files, largeModel, largeMap] = inputs(join(trial, 'large'), 'benchmark');
    assert.ok(statSync(files).size > 128 * 1024 * 1024);
    await session(browser, join(trial, 'separate'), async ({at, submit, trends}) => {
      await at('#history-empty').waitFor();
      await submit({files, model: largeModel, mapping: largeMap, checkProgress: true});
      assert.match(await at('#history-jobs').innerText(), /42,432 records/);
      // At hour 95, writer i contributes 95 + i MSU.
      await trends(0, [['2025-01-01', 34 * 95 + 595, '96 / 744', 'Partial']]);
    });
    console.log('Native History passed folder import, restart, retry, late data, saved Trends, requery and >128 MiB import.');
  } finally {
    if (browser) await browser.close();
    rmSync(trial, {recursive: true, force: true});
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
