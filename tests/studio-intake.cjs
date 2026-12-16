/* Exercise SMF inspection and deferred analysis through the signed-in source launcher. */
const assert = require('node:assert/strict');
const {execFileSync, spawn} = require('node:child_process');
const {once} = require('node:events');
const {mkdtempSync, rmSync} = require('node:fs');
const {tmpdir} = require('node:os');
const {join, resolve} = require('node:path');
const {chromium} = require('playwright');

const project = resolve(__dirname, '..');
const python = process.env.COST_ANALYZER_TEST_PYTHON || 'python3';

function inputs(directory) {
  return JSON.parse(execFileSync(python, ['-c', `
import gzip, json, struct, sys, zipfile
from pathlib import Path
from examples.make_late_input_demo import write
from smf70 import iter_records
from test_terse_smf import _file
from test_smf70_split import pieces

base = Path(sys.argv[1])
capture, _, _, model, mapping, activity = write(base)
with capture.open("rb") as stream:
    records = list(iter_records(stream))
split = base / "incomplete.rdw"
mixed = base / "mixed.rdw"
split.write_bytes(pieces()[1])
mixed.write_bytes(pieces()[1] + records[0])
folder = base / "delivery"
folder.mkdir()
(folder / "file.TRS").write_bytes(_file(2, [*(b + 1 for b in records[0][4:]), 257]))
(folder / "note.txt").write_text("exclude")
def frame(payload, flag=0):
    return struct.pack(">HBB", len(payload)+4, flag, 0) + payload
blocked = base / "blocked.gz"
blocked.write_bytes(gzip.compress(b"".join(frame(r) for r in records[::2])))
archive = base / "spans.zip"
with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
    for n in [1, 3]:
        z.writestr(str(n), b"".join(frame(r[4:64], 1) + frame(r[64:], 2) for r in records[n::4]))
print(json.dumps([blocked, archive, model, mapping, activity, folder, split, mixed], default=str))
`, directory], {cwd: project}));
}

async function session(browser, store, files, noDuckDB = false) {
  const server = spawn(python, [...(noDuckDB ? ['-S'] : []), join(project, 'start.py'), '--port', '0', '--no-browser', '--store', store],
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
    await at('#rail [data-act="nav:data"]').click();
    await at('main [data-act="nav:history"]').click();
    await at('#history-empty').waitFor();
    const [blocked, archive, model, mapping, activity, folder, split, mixed] = files;
    const report = at('#history-report');
    const consent = at('#history-consent');
    const pick = at('#history-files');
    async function inspect(status = 200) {
      const [response] = await Promise.all([
        page.waitForResponse(r => r.url() === origin + '/api/history/inspect'),
        at('#history-inspect').click()
      ]);
      assert.equal(response.status(), status, await response.text());
      await at('#history-scan').filter({hasText: status === 200 ? /complete/ : /byte offset/}).waitFor();
    }
    async function fits() {
      assert.ok(await at('#site-history').evaluate(el =>
        el.scrollWidth <= el.clientWidth && document.documentElement.scrollWidth <= window.innerWidth));
    }
    await at('#history-picker').evaluate(picker => {
      const dataTransfer = new DataTransfer();
      dataTransfer.items.add(new File([new Uint8Array([0, 60, 0, 0, 1])], 'broken.rdw'));
      picker.dispatchEvent(new DragEvent('drop', {dataTransfer}));
    });
    assert.match(await at('#history-count').innerText(), /broken.rdw/);
    await inspect(422);
    assert.match(await at('#history-scan').innerText(), /Truncated/);
    assert.match(await at('#history-scan').innerText(), /verified records.*Unread remainder/i);
    assert.doesNotMatch(await at('#history-scan').innerText(), /SITE RDW|binary transfer/i);
    assert.ok(await report.isHidden());
    await at('#history-clear').click();
    await at('#history-folder').setInputFiles(folder);
    assert.match(await at('#history-count').innerText(), /1 file selected.*1 excluded/);
    await inspect();
    assert.match(await report.innerText(), /include SMF 72-3.*file.TRS.*PACK.*SMF 70-1/s);
    await at('#history-clear').click();
    await pick.setInputFiles([split, mixed]);
    await inspect();
    for (const [index, rows] of [0, 1].entries()) {
      const file = await report.locator('article').nth(index).innerText();
      assert.ok(file.includes('File ' + (index + 1) + ' · Incomplete RMF splits · 1 SMF 70-1 record excluded.'), file);
      assert.match(file, /Supply all pieces of each split group together in one input file/);
      assert.ok(file.includes('Preview rows ' + rows), file);
    }
    await pick.setInputFiles([blocked, archive]);
    await inspect();
    const preview = await report.innerText();
    for (const detail of ['File 2 · Member 2', 'Unread 0 bytes', 'Preview rows', 'BDW', 'gzip', 'SDW', 'zip', '5,760 spanned', 'SMF 70-1', 'CP037', '2024-01-02']) {
      assert.ok(preview.includes(detail), preview);
    }
    assert.equal(await consent.isChecked(), false);
    assert.equal(await at('#history-only').isChecked(), false);
    if (noDuckDB) {
      const posts = [];
      page.on('request', request => {
        if (request.method() === 'POST') posts.push(request.url());
      });
      await consent.check();
      const [ready] = await Promise.all([
        page.waitForResponse(r => r.url() === origin + '/api/history/preflight'),
        at('#history-submit').click()
      ]);
      assert.equal((await ready.json()).ready, false);
      await at('#history-message').filter({hasText: /DuckDB.*python start.py --check-site/}).waitFor();
      assert.ok(await at('#history-inspect').isEnabled());
      assert.ok(await at('#history-submit').isEnabled());
      assert.deepEqual(posts, []);
      assert.deepEqual(errors, []);
      return;
    }
    await fits();
    await page.setViewportSize({width: 375, height: 812});
    await fits();
    await at('#history-import summary').click();
    await at('#history-framing').selectOption('rdw');
    assert.ok(await report.isHidden());
    await inspect(422);
    await at('#history-framing').selectOption('auto');
    await at('#history-encoding').selectOption('cp500');
    await inspect();
    assert.match(await report.innerText(), /CP500/);
    const [listing] = await Promise.all([
      page.waitForResponse(r => r.url() === origin + '/api/history'),
      at('#history-refresh').click()
    ]);
    assert.deepEqual((await listing.json()).jobs, []);
    await at('#history-empty').waitFor();
    await at('#history-mapping').setInputFiles(mapping);
    await at('#history-only').check();
    await consent.check();
    await at('#history-submit').click();
    const saved = at('#history-jobs [data-status=complete]');
    await saved.filter({hasText: 'Imported'}).waitFor();
    assert.equal(await saved.locator('[data-open]').count(), 0);
    assert.match(await saved.innerText(), /11,520 records/);
    assert.match(await saved.innerText(), /CP500/);
    assert.ok(await report.isHidden());
    await fits();
    await at('#history-reuse').check();
    await at('#history-model').setInputFiles(model);
    await at('#history-activity').setInputFiles(activity);
    await consent.check();
    await at('#history-submit').click();
    await saved.locator('[data-open=trends]').click();
    await at('.tr-table tr[data-start="2024-02-02T00:00:00"]').waitFor();
    assert.deepEqual(errors, []);
  } finally {
    if (page) await page.close();
    if (server.kill('SIGINT')) await once(server, 'exit');
  }
}

(async () => {
  const trial = mkdtempSync(join(tmpdir(), 'studio-intake-'));
  let browser;
  try {
    browser = await chromium.launch({executablePath: process.env.COST_ANALYZER_TEST_BROWSER,
      headless: true, args: ['--no-proxy-server']});
    const files = inputs(trial);
    await session(browser, join(trial, 'without-duckdb'), files, true);
    await session(browser, join(trial, 'store'), files);
    console.log('Studio intake passed inspection, overrides, recovery, archive import and deferred analysis.');
  } finally {
    if (browser) await browser.close();
    rmSync(trial, {recursive: true, force: true});
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
