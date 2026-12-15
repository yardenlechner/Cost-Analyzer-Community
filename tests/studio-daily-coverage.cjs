/* Hosted Studio acceptance through the default URL and the real browser analyzer. */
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
const root = mkdtempSync(join(tmpdir(), 'studio-daily-'));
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
    const fits = async () => {
      await page.evaluate(() => document.fonts.ready);
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
        'Horizontal overflow at ' + page.viewportSize().width);
    };
    const loc = selector => page.locator(selector);
    const daily = id => loc('#daily-' + id);
    const captures = loc('#smf-files');
    const download = async button => {
      const [result] = await Promise.all([page.waitForEvent('download'), button.click()]);
      return readFileSync(await result.path(), 'utf8');
    };
    const table = id => daily(id).locator('tbody tr').evaluateAll(rows =>
      rows.map(row => Array.from(row.cells, cell => cell.innerText.trim())));
    const field = name => loc('#analysis-form input[name=' + name + ']');
    const scan = async (files, issue) => {
      if (files) await captures.setInputFiles(files);
      await daily('check').press('Enter');
      await loc('#scan-status').filter({hasText: /Count complete|failed/i}).waitFor({timeout: 120000});
      assert.match(await loc('#scan-status').innerText(), /Count complete/);
      await daily('summary').waitFor();
      if (issue) {
        assert.match(await daily('summary').innerText(), issue);
        assert.equal((await table('rows')).length, 0);
        assert.doesNotMatch(await daily('gaps').innerText(), /No gaps/);
        assert.ok(await daily('pin').isDisabled());
        assert.ok(await daily('export').isDisabled());
      } else assert.ok(await daily('rows').isVisible(), await daily('summary').innerText());
    };

    // Keep all 34 writers, registrations and exact hourly values. One sample
    // per writer-hour keeps the routine check below the normal 128 MiB limit.
    const minutes = 60;
    run('-c', `
from examples.benchmark_month_capture import make_inputs, rmf
from pathlib import Path
import struct, sys
root = Path(sys.argv[1])
source, *_ = make_inputs(root, 744, 34, int(sys.argv[2]), True)
size, remainder = divmod(source.stat().st_size, 31)
assert not remainder
with source.open("rb") as capture:
    for day in range(1, 32):
        data = capture.read(size)
        (root / f"private-{day*17%31}.rdw").write_bytes(data)
        if day == 10:
            (root / "repeat.rdw").write_bytes(data)
            changed = bytearray(data)
            # The first writer at hour 216 has 217 MSU. Change only its LAC.
            struct.pack_into(">I", changed, rmf.HEADER_LENGTH + rmf.PRODUCT_LENGTH + 36, 218)
            (root / "different.rdw").write_bytes(changed)
            first_size = int.from_bytes(data[:2], "big")
            (root / "one.rdw").write_bytes(data[:first_size])
            (root / "other.rdw").write_bytes(changed[:first_size])
            alias = bytearray(data[:first_size])
            alias[14:18] = rmf.ebcdic("X002", 4)
            (root / "same-physical.rdw").write_bytes(alias)
source.unlink()
`, root, String(minutes));
    const days = Array.from({length: 31}, (_, i) => file('private-' + ((i+1)*17%31) + '.rdw'));
    const sids = Array.from({length: 34}, (_, i) => 'X' + String(i+1).padStart(3, '0'));
    const january = '2025-01-01T00:00:00', february = '2025-02-01T00:00:00';
    const date = day => day === 32 ? february : '2025-01-' + String(day).padStart(2, '0') + 'T00:00:00';
    const gap = (usageMonth, sid, start, end, hours) =>
      ({usageMonth, sid, start, end, hours, reason: 'Missing 70-1 intervals'});
    const ordered = gaps => gaps.slice().sort((a,b) => a.sid.localeCompare(b.sid) || a.start.localeCompare(b.start));
    const checkGaps = async (settings, gaps) => {
      assert.deepEqual(await table('gaps'), ordered(gaps).map(item => Object.values(item).map(String)));
      const json = JSON.parse(await download(daily('export')));
      assert.deepEqual({...json, gaps: ordered(json.gaps)}, {...settings, gaps: ordered(gaps)});
      const csv = (await download(daily('csv'))).replace(/^\uFEFF/, '').trim().split(/\r?\n/);
      // Only plain fixture values are expected. Whitelist all fields in both
      // downloads, including when the input filenames contain private labels.
      const rows = csv.map(line => line.split(',').map(value => value.replace(/^"(.*)"$/, '$1')).join(','));
      assert.equal(rows.shift(), 'usageMonth,sid,start,end,hours,reason');
      assert.deepEqual(rows.sort(), gaps.map(item => Object.values(item).join(',')).sort());
    };

    await page.goto(origin + '/');
    await click('import');
    await click('raw');
    // Even with no uncontested starts, both records establish the same nominal interval.
    await scan([file('one.rdw'), file('other.rdw')]);
    assert.deepEqual((await table('rows')).map(row => row.slice(0, 5)), [['X001', '0 / 1', '1', '0', '1']]);
    assert.equal((await table('gaps'))[0].at(-1), 'Conflicting 70-1 readings');
    // Missing model members and aliases for the same physical partition
    // must never produce a clean audit, even with a plausible-looking map.
    const model = {start: date(10), end: '2025-01-10T01:00:00', interval_minutes: minutes, cpcs: {FOO: ['LP01', 'LP02']}};
    await field('model').setInputFiles({name: 'roster.json', mimeType: 'application/json', buffer: Buffer.from(JSON.stringify(model))});
    await scan([file('one.rdw')], /complete SID map/);
    const map = async rows => field('mapping').setInputFiles({name: 'map.csv', mimeType: 'text/csv',
      buffer: Buffer.from('sid,cpc,lpar\n' + rows)});
    await map('X001,FOO,LP01\n');
    await scan([file('one.rdw')], /complete SID map/);
    await map('X001,FOO,LP01\nX002,FOO,LP02\n');
    await scan([file('one.rdw')]);
    assert.deepEqual((await table('rows')).map(row => row.slice(0, 3)), [['X001', '1 / 1', '0'], ['X002', '0 / 1', '1']]);
    await scan([file('one.rdw'), file('same-physical.rdw')], /same physical partition/);
    await field('model').setInputFiles([]);
    await field('mapping').setInputFiles([]);
    await scan([days[9], file('repeat.rdw'), file('different.rdw')]);
    const overlaps = await table('rows');
    const perDay = 24 * 60 / minutes;
    assert.deepEqual(overlaps.map(row => row.slice(0, 5)), sids.map((sid, i) => i === 0 ?
      [sid, '23 / 24', '1', String(2*perDay - 1), '1'] :
      [sid, '24 / 24', '0', String(2*perDay), '0']));
    await checkGaps({start: date(10), end: date(11), usagePeriod: 'calendar', intervalMinutes: minutes}, [
      {...gap('2025-01', 'X001', date(10), '2025-01-10T01:00:00', 1), reason: 'Conflicting 70-1 readings'}
    ]);
    await daily('end').fill(date(10).slice(0, 16));
    assert.ok(await daily('pin').isDisabled());
    assert.ok(await daily('export').isDisabled());
    assert.equal((await table('rows')).length, 0);
    await scan([file('different.rdw'), file('repeat.rdw'), days[9]]);
    assert.deepEqual(await table('rows'), overlaps);

    run('examples/make_late_input_demo.py', root);
    await scan([file('without-boundary-day.rdw')]);
    await daily('cycle').selectOption('2');
    await checkGaps({start: '2024-01-02T00:00:00', end: '2024-03-02T00:00:00',
      usagePeriod: 'bmc', intervalMinutes: 30}, ['A001', 'A002', 'A003', 'B001'].flatMap(sid => [
        gap('2024-01', sid, '2024-02-01T12:00:00', '2024-02-02T00:00:00', 12),
        gap('2024-02', sid, '2024-02-02T00:00:00', '2024-02-02T12:00:00', 12)
      ]));

    const expected = {start: january, end: february, usagePeriod: 'calendar', intervalMinutes: minutes};
    const missing = day => days.filter((_, index) => index !== day-1);
    const checkDay = async day => {
      assert.match(await daily('summary').innerText(), /34 of 34 writers affected/);
      assert.deepEqual((await table('rows')).map(row => row.slice(0, 5)),
        sids.map(sid => [sid, '720 / 744', '24', '0', '0']));
      await checkGaps(expected, sids.map(sid => gap('2025-01', sid, date(day), date(day+1), 24)));
    };
    for (const day of [1, 31]) {
      await scan(missing(day));
      await daily('cycle').selectOption('1');
      await daily(day === 1 ? 'start' : 'end').fill((day === 1 ? january : february).slice(0, 16));
      await daily('end').press('Tab');
      await checkDay(day);
    }

    await page.getByText('Framing and site inputs', {exact: true}).click();
    await loc('#framing').selectOption('rdw');
    await field('model').setInputFiles(file('model.json'));
    await field('mapping').setInputFiles(file('sid.csv'));
    await loc('#stream-capture').check();
    await scan(missing(10).reverse());
    await checkDay(10);
    assert.deepEqual((await table('rows')).map(row => row.slice(5)),
      sids.map(sid => ['BENCH', 'LP' + sid.slice(-2)]));
    await fits();
    await page.setViewportSize({width: 390, height: 844});
    await fits();
    await page.setViewportSize(desktop);
    await daily('pin').click();
    await daily('cycle').selectOption('2');
    assert.match(await daily('repair').innerText(), /Cannot compare/);
    await daily('cycle').selectOption('1');
    const [add] = await Promise.all([page.waitForEvent('filechooser'), loc('#add-captures').click()]);
    await add.setFiles(days[9]);
    assert.ok(await daily('summary').isHidden(), 'Adding files invalidates the old counts.');
    await scan();
    assert.match(await daily('repair').innerText(), /816 restored.*0 lost/s);
    assert.deepEqual((await table('rows')).map(row => row.slice(0, 5)),
      sids.map(sid => [sid, '744 / 744', '0', '0', '0']));
    assert.match(await daily('gaps').innerText(), /No gaps/);
    for (const id of ['export', 'csv']) assert.ok(await daily(id).isDisabled());

    await loc('#run-analysis').click();
    await loc('#source-name').filter({hasText: 'private-'}).waitFor({timeout: 180000});
    await openTool(page, 'reports');
    const [zip] = await Promise.all([page.waitForEvent('download'), loc('#zip-download').click()]);
    await zip.saveAs(file('repaired.zip'));
    async function peaks() {
      await at('#bar').filter({hasText: 'Local report'}).waitFor();
      await click('peak');
      assert.equal(await at('#cpc').inputValue(), 'BENCH');
      assert.equal(await at('#month').inputValue(), '2025-01');
      await at('#scope').selectOption({label: 'BENCH REGISTERED'});
      const ties = await at('#tied option').evaluateAll(items => items.map(o => o.value).filter(Boolean));
      assert.deepEqual(ties, ['2025-01-31T22:00:00', '2025-01-31T23:00:00']);
      for (const hour of ties) {
        await at('#tied').selectOption(hour);
        assert.equal(await at('#hour').inputValue(), hour);
        assert.match(await at('#peak-guide').innerText(), /12,920 MSU/);
      }
    }
    await loc('#rail .navbtn[data-act="nav:overview"]').click();
    await peaks();
    await page.reload();
    await click('import');
    const [open] = await Promise.all([page.waitForEvent('filechooser'), click('choose')]);
    await open.setFiles(file('repaired.zip'));
    await peaks();
    assert.deepEqual(errors, []);
    console.log('Verified 34 daily BENCH writers, missing edges, overlaps, usage-month exports, 816 restored writer-hours and two 12,920 MSU peaks after reopening.');
  } finally {
    await browser?.close();
    server?.kill();
    rmSync(root, {recursive: true, force: true});
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
