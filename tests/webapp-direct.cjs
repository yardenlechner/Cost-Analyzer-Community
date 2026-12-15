/* Direct local reading through the hosted Analyze files form. */
const openTool = require('./studio-navigation.cjs');
const assert = require('node:assert/strict');
const {execFileSync, spawn} = require('node:child_process');
const {mkdtempSync, readFileSync, rmSync, statSync, writeFileSync} = require('node:fs');
const {tmpdir} = require('node:os');
const {join, resolve} = require('node:path');
const {chromium} = require('playwright');

const project = resolve(__dirname, '..');
const example = file => join(project, 'examples', file);
const python = process.env.COST_ANALYZER_TEST_PYTHON || 'python3';
const root = mkdtempSync(join(tmpdir(), 'site-capture-'));
const run = (...args) => execFileSync(python, args, {cwd: project});
const wait = (page, selector, text) => page.waitForFunction(([selector, text]) =>
  document.querySelector(selector)?.textContent.includes(text), [selector, text], {timeout: 65000});

(async () => {
  let server, browser, timer;
  try {
    const dist = join(root, 'hosted');
    run('webapp/build.py', '--mode', 'hosted', '--out', dist);
    server = spawn(python, ['-u', '-m', 'http.server', '0', '--bind', '127.0.0.1', '--directory', dist]);
    const port = await new Promise((done, reject) => {
      const timer = setTimeout(() => reject(new Error('Hosted test server did not start')), 10000);
      server.stdout.on('data', bytes => {
        const match = String(bytes).match(/port (\d+)/);
        if (match) { clearTimeout(timer); done(match[1]); }
      });
      server.on('error', error => { clearTimeout(timer); reject(error); });
    });
    browser = await chromium.launch({executablePath: process.env.COST_ANALYZER_TEST_BROWSER, headless: true, args: ['--no-proxy-server']});
    const page = await browser.newPage({viewport: {width: 390, height: 844}});
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    const origin = `http://127.0.0.1:${port}`;
    page.context().on("request", req => {
      if (!req.url().startsWith(origin + "/") || req.method() !== "GET" || req.postData() || new URL(req.url()).search) errors.push(req.url());
    });
    await page.goto(origin + "/#analyze");
    const runButton = page.locator('#run-analysis');
    await page.waitForFunction(() => !document.querySelector('#run-analysis').disabled, null, {timeout: 65000});
    const captures = page.locator('#smf-files');
    const mapping = page.locator('[name=mapping]');

    const mode = process.argv[2] || 'small';
    const hours = {small: 4, dense: 96, framed: 96, month: 744}[mode];
    const gb = {'1GB': 1, '5GB': 5, '10GB': 10}[mode];
    assert.ok(hours || gb, 'Choose small, dense, framed, month, 1GB, 5GB or 10GB');
    const writers = hours === 4 ? 4 : 34;
    const model = page.locator('[name=model]');
    const direct = page.locator('#stream-capture');
    const framing = page.locator('#framing');
    const zip = page.locator('#zip-download');
    const timeout = 1800000;
    const navigate = view => openTool(page, view);
    await direct.press('Space');
    assert.ok(await direct.isChecked());
    await page.getByText('Framing and site inputs').click();
    assert.ok(await runButton.isDisabled());
    await framing.selectOption('rdw');
    assert.ok(await runButton.isDisabled());
    let bytes;
    if (hours) {
      run('-c', `
from examples.benchmark_month_capture import make_inputs
from pathlib import Path
import sys
make_inputs(Path(sys.argv[1]), ${hours}, ${writers}, 5, True)`, root);
      const source = join(root, 'capture.rdw');
      bytes = statSync(source).size;
      assert.equal(bytes, {4:156416, 96:144712704, 744:1121523456}[hours]);
      await model.setInputFiles(join(root, 'model.json'));
      await mapping.setInputFiles(join(root, 'sid.csv'));
      if (hours === 4) {
        await framing.selectOption('auto');
        assert.ok(await runButton.isDisabled());
        await page.locator('#pricing-details summary').click();
        for (const format of ['bdw', 'sdw']) {
          for (const name of ['historical', 'derive_profiles', 'job_windows']) {
            const field = page.locator('[name=' + name + ']');
            await field.check();
            await framing.selectOption(format);
            assert.ok(await runButton.isDisabled());
            await wait(page, '#input-sizes', 'use the CLI');
            await framing.selectOption('rdw');
            assert.ok(await runButton.isEnabled());
            await field.uncheck();
          }
        }
        // The engine worker also checks requests independently of the form.
        for (const key of ['historical','derive_profiles','job_windows','native_scrt_n5','monthly_wlm_contributors','mixed']) {
          const error = await page.evaluate(key => new Promise(resolve => {
            const worker = new Worker('./browser-workbench-worker.js');
            worker.onmessage = ({data}) => { worker.terminate(); resolve(data.message); };
            const files = [{format:'sdw', data:new Blob()}], parameters = {model:new Uint8Array()}, options = {};
            if (key === 'mixed') files.push({format:'bdw', data:new Blob()});
            else if (['native_scrt_n5','monthly_wlm_contributors'].includes(key)) parameters[key] = new Uint8Array();
            else options[key] = true;
            worker.postMessage({files, options, parameters});
          }), key);
          assert.match(error, key === 'mixed' ? /one explicit framing/ : /full RDW copy/);
        }
        await framing.selectOption('rdw');
        const buffer = Buffer.from([80,75,3,4]);
        await captures.setInputFiles({name:'capture.zip', mimeType:'application/zip', buffer});
        assert.ok(await runButton.isDisabled());
        await captures.setInputFiles({name:'renamed.rdw', mimeType:'application/octet-stream', buffer});
        await runButton.click();
        await wait(page, '#announcement', 'Extract ZIPs');
        await page.locator('[name=activity]').evaluate(input => {
          const transfer = new DataTransfer();
          transfer.items.add(new File([new Uint8Array(32 << 20)], 'extra.csv'));
          input.files = transfer.files;
          input.dispatchEvent(new Event('change', {bubbles:true}));
        });
        assert.ok(await runButton.isDisabled());
        await page.locator('[name=activity]').setInputFiles([]);
      }
      await captures.setInputFiles(source);
      if (hours === 4) {
        // Two same-named files split at a record boundary must remain distinct.
        await captures.evaluate(input => {
          const file = input.files[0], transfer = new DataTransfer();
          for (const part of [file.slice(0, 796), file.slice(796)]) transfer.items.add(new File([part], file.name));
          input.files = transfer.files;
          input.dispatchEvent(new Event('change', {bubbles:true}));
        });
      }
      run('cost_analyzer.py', source, '--model', join(root, 'model.json'), '--map', join(root, 'sid.csv'),
        '--out', join(root, 'cli.zip'), '--label', hours === 4 ? 'capture.rdw + capture.rdw' : 'capture.rdw');
    } else {
      await model.setInputFiles(example('evidence-model.json'));
      await mapping.setInputFiles(example('synthetic70-map.csv'));
      // Repeat references to a single file-backed Blob. Chromium may retain
      // copies of partial slices when a large synthetic Blob is memory-backed.
      const path = join(root, 'padding.rdw');
      const data = Buffer.alloc(32000000);
      for (let at = 0; at < data.length; at += 32000) {
        data.writeUInt16BE(32000, at);
        data[at + 5] = 255;
      }
      writeFileSync(path, data);
      await captures.setInputFiles([example('synthetic70.rdw'), path, example('evidence89.rdw')]);
      bytes = await captures.evaluate((input, gb) => {
        const [first, block, last] = input.files;
        const remainder = new Uint8Array(1696);
        new DataView(remainder.buffer).setUint16(0, remainder.length);
        remainder[5] = 255;
        const records = gb * 31250 - 1;
        const parts = Array(Math.floor(records / 1000)).fill(block);
        const source = new File([first, ...parts, block.slice(0, records % 1000 * 32000), remainder, last], 'padded.rdw');
        const transfer = new DataTransfer();
        transfer.items.add(source);
        input.files = transfer.files;
        input.dispatchEvent(new Event('change', {bubbles:true}));
        return source.size;
      }, gb);
      assert.equal(bytes, gb * 1e9);
    }
    if (bytes > 128 * 2**20) {
      await direct.uncheck();
      assert.ok(await runButton.isDisabled());
      await direct.check();
    }
    const old = await zip.getAttribute('href');
    await wait(page, '#contributors', '155 = 100 + 55 MSU');
    assert.ok(old?.startsWith('blob:'));
    // Record only first/last counts and phase transitions, even for the GB runs.
    const observe = (cancel, previous = old) => page.evaluate(({cancel, old}) => {
      const status = document.querySelector('#run-progress');
      const trace = window.trace = {phases: [], previous: true, ordered: true};
      const observer = new MutationObserver(() => {
        const text = status.textContent;
        if (!text || text.includes('canceled') || status.classList.contains('error')) {
          observer.disconnect();
          return;
        }
        const read = text.match(/^Reading file (.+) · ([\d,]+) of ([\d,]+) bytes read in total$/);
        if (read) {
          const bytes = Number(read[2].replaceAll(',', ''));
          trace.ordered &&= bytes > (trace.bytes || 0);
          trace.bytes = bytes;
          trace.first ||= text;
          trace.last = text;
          if (cancel) document.querySelector('#cancel-run').click();
        }
        const phase = text.split(' ')[0];
        if (['Reading','Processing','Writing','Opening'].includes(phase) && trace.phases.at(-1) !== phase)
          trace.phases.push(phase);
        trace.previous &&= document.querySelector('#zip-download').getAttribute('href') === old;
      });
      observer.observe(status, {childList:true});
    }, {cancel, old:previous});
    const file = hours === 4 ? '2 · capture.rdw' : hours ? '1 · capture.rdw' : '1 · padded.rdw';
    const total = bytes.toLocaleString('en-US');
    const first = `Reading file 1 of ${file} · ${hours === 4 ? '796' : '1,000,000'} of ${total} bytes read in total`;
    await observe(true);
    await runButton.press('Enter');
    await wait(page, '#announcement', 'Analysis canceled.');
    assert.equal(await page.evaluate(() => window.trace.first), first);
    assert.equal(await zip.getAttribute('href'), old);
    await wait(page, '#contributors', '155 = 100 + 55 MSU');
    await navigate('reports');
    const [previousZip] = await Promise.all([page.waitForEvent('download'), zip.click()]);
    const prior = join(root, 'prior.zip');
    await previousZip.saveAs(prior);
    run('-c', `
from zipfile import ZipFile
import json, sys
with ZipFile(sys.argv[1]) as z:
    assert z.testzip() is None
    assert any(r['cpc']=='CPC-A' and r['peak_msu']=='155' for r in json.loads(z.read('capacity.json'))['peaks'])`, prior);
    await navigate('analyze');
    await observe(false);
    // Linux RSS across this test's Chromium process tree, including shared pages per process.
    let rssKiB = 0;
    if (process.platform === 'linux') timer = setInterval(() => {
      const children = new Map();
      for (const line of String(execFileSync('ps', ['-eo','pid=,ppid=,rss='])).trim().split('\n')) {
        const [pid, parent, rss] = line.trim().split(/\s+/).map(Number);
        if (!children.has(parent)) children.set(parent, []);
        children.get(parent).push({pid, rss});
      }
      const sum = pid => (children.get(pid) || []).reduce((n, child) =>
        child.pid === server.pid ? n : n + child.rss + sum(child.pid), 0);
      rssKiB = Math.max(rssKiB, sum(process.pid));
    }, 500);
    const started = Date.now();
    await runButton.click();
    await page.waitForFunction(old => document.querySelector('#announcement.error') ||
      document.querySelector('#zip-download').getAttribute('href') !== old, old, {timeout});
    assert.equal(await page.locator('#announcement.error').count(), 0, await page.locator('#announcement').textContent());
    clearInterval(timer);
    const elapsed = Date.now() - started;
    const trace = await page.evaluate(() => window.trace);
    assert.equal(trace.first, first);
    assert.equal(trace.last, `Reading file ${file[0]} of ${file} · ${total} of ${total} bytes read in total`);
    assert.ok(trace.ordered && trace.previous);
    assert.deepEqual(trace.phases, ['Reading','Processing','Writing','Opening']);
    assert.ok(await page.locator('#run-progress').isHidden());
    console.log({mode, elapsed, rssKiB, stats:await page.locator('#stats').innerText()});
    const report = join(root, 'browser.zip');
    const peaks = {4:[22,10],96:[3825,1904],744:[25857,12920]}[hours] || [155,85];
    const checkOverview = async () => {
      await wait(page, '#stats', peaks[0].toLocaleString('en-US') + ' MSU');
      if (hours) await page.locator('#scope').selectOption({label:'BENCH REGISTERED'});
      else {
        await page.locator('#scope').selectOption({label:'DEMO-REGISTERED'});
        await wait(page, '#contributors', '155 = 100 + 55 MSU');
        await page.locator('#cpc').selectOption({label:'CPC-B'});
      }
      await wait(page, '#stats', peaks[1].toLocaleString('en-US') + ' MSU');
    };
    await checkOverview();
    if (hours === 4) {
      // LP01 is outside this product at midnight. Its raw capacity still has 12 starts.
      await page.selectOption('#lpar', 'LP01');
      await page.selectOption('#hour', '2025-01-01T00:00:00');
      await page.locator('#trace-panel summary').press('Enter');
      await page.locator('#trace-run').press('Enter');
      await wait(page, '#trace-status', '12 distinct starts · Mean LAC 1 MSU');
      const records = page.locator('#trace-records tbody tr');
      assert.equal(await records.count(), 12);
      assert.deepEqual(await records.first().locator('td').allTextContents(),
        ['1', 'capture.rdw', '0', 'X001', '2025-01-01 00:00:00', '300', '1', 'Counted']);
      assert.deepEqual(await records.nth(1).locator('td').allTextContents(),
        ['2', 'capture.rdw', '2388', 'X001', '2025-01-01 00:05:00', '300', '1', 'Counted']);
      await page.selectOption('#lpar', '');
    }
    await navigate('reports');
    const [download] = await Promise.all([page.waitForEvent('download'), zip.click()]);
    await download.saveAs(report);
    console.log({mode, bytes, elapsed, archive: statSync(report).size, peaks});
    const result = run('-c', `
from examples.benchmark_month_capture import verify, archive_digests
from pathlib import Path
from zipfile import ZipFile
import json, sys
p = Path(sys.argv[1])
with ZipFile(p) as z:
    counts = json.loads(z.read('counts.json'))
    print(counts)
    assert counts['records_read'] == ${hours ? hours * writers * 13 : gb * 31250 + 60}
    assert len(z.namelist()) == 12
    if ${gb || 0}:
        assert counts['intervals'] == 48 and counts['registrations'] == 12
        assert sorted((r['cpc'], r['peak_msu']) for r in json.loads(z.read('capacity.json'))['peaks']
                      if r['product']=='DEMO-REGISTERED') == [('CPC-A','155'),('CPC-B','85')]
    else:
        lpars = json.loads((p.parent/'model.json').read_bytes())['cpcs']['BENCH']
        peaks, browser = verify(p, lpars, ${hours || 0}, 5, True)
        with ZipFile(p.parent/'cli.zip') as cli:
            baseline = archive_digests(cli)
            assert browser == baseline, [k for k in browser if browser[k] != baseline.get(k)]
        print(peaks)`, report);
    console.log(String(result));
    if (hours === 4 || process.env.COST_ANALYZER_TEST_TRUNCATED) {
      const previous = await zip.getAttribute('href');
      await navigate('analyze');
      await direct.uncheck();
      assert.ok(await page.locator('#pending-inputs').isVisible());
      await page.locator('#restore-inputs').click();
      assert.ok(await direct.isChecked());
      const offset = await captures.evaluate(input => {
        const files = [...input.files], last = files.pop(), transfer = new DataTransfer();
        for (const file of files) transfer.items.add(file);
        transfer.items.add(new File([last.slice(0, -1)], last.name));
        input.files = transfer.files;
        input.dispatchEvent(new Event('change', {bubbles:true}));
        return last.size - 184;
      });
      await observe(false);
      await runButton.click();
      await page.waitForSelector('#announcement.error', {timeout});
      const error = await page.locator('#announcement').textContent();
      assert.ok(error.startsWith(`File ${file[0]} of ${file} · `), error);
      assert.doesNotMatch(error, /workbench-(run|captures)/);
      const last = await page.evaluate(() => window.trace.last);
      const truncated = (bytes - 1).toLocaleString('en-US');
      assert.equal(last, `Reading file ${file[0]} of ${file} · ${truncated} of ${truncated} bytes read in total`);
      assert.ok((await page.locator('#announcement').textContent()).includes('offset ' + offset + ': truncated record body'));
      assert.equal(await zip.getAttribute('href'), previous);
    }
    if (hours === 4 || mode === 'framed') {
      for (const format of ['bdw', 'sdw']) {
        await navigate('analyze');
        const path = join(root, 'capture.' + format);
        run('-c', `
from examples.benchmark_framing import wrap
from pathlib import Path
import sys
wrap(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[2].endswith('.bdw'))`, join(root, 'capture.rdw'), path);
        const size = statSync(path).size;
        const overhead = format === 'bdw' ? 12 : 4;
        assert.equal(size, bytes + hours * writers * 13 * overhead);
        await framing.selectOption(format);
        await captures.setInputFiles(path);
        // Reuse the RDW run's exact label for byte comparisons of report pages.
        await captures.evaluate((input, split) => {
          const file = input.files[0], transfer = new DataTransfer();
          for (const part of split ? [file.slice(0,split), file.slice(split)] : [file])
            transfer.items.add(new File([part], 'capture.rdw'));
          input.files = transfer.files;
          input.dispatchEvent(new Event('change', {bubbles:true}));
        }, hours === 4 ? 796 + overhead : 0);
        assert.ok(await runButton.isEnabled());
        const before = await zip.getAttribute('href');
        await observe(false, before);
        await runButton.press('Enter');
        await page.waitForFunction(before => document.querySelector('#announcement.error') ||
          document.querySelector('#zip-download').getAttribute('href') !== before, before, {timeout});
        assert.equal(await page.locator('#announcement.error').count(), 0, await page.locator('#announcement').textContent());
        const progress = await page.evaluate(() => window.trace);
        assert.equal(progress.bytes, size);
        assert.ok(progress.ordered && progress.previous);
        assert.deepEqual(progress.phases, ['Reading','Processing','Writing','Opening']);
        await checkOverview();
        await navigate('reports');
        const [download] = await Promise.all([page.waitForEvent('download'), zip.click()]);
        const wrapped = join(root, format + '.zip');
        await download.saveAs(wrapped);
        run('-c', `
from examples.benchmark_month_capture import archive_digests
from zipfile import ZipFile
import sys
with ZipFile(sys.argv[1]) as rdw, ZipFile(sys.argv[2]) as candidate:
    assert len(candidate.namelist()) == 12 and archive_digests(rdw) == archive_digests(candidate)`, report, wrapped);
        await navigate('analyze');
        const previous = await zip.getAttribute('href');
        // The final 184-byte registration has two segments of 90 payload bytes each.
        // Even a matching continuation in another file must not repair it.
        await captures.evaluate((input, tail) => {
          const files = [...input.files], last = files.pop(), transfer = new DataTransfer();
          for (const file of files) transfer.items.add(file);
          transfer.items.add(new File([last.slice(0, -tail)], last.name));
          transfer.items.add(new File([last.slice(-tail)], 'continuation'));
          input.files = transfer.files;
          input.dispatchEvent(new Event('change', {bubbles:true}));
        }, format === 'bdw' ? 98 : 94);
        await runButton.click();
        await page.waitForSelector('#announcement.error', {timeout});
        const error = await page.locator('#announcement').textContent();
        assert.ok(error.startsWith(hours === 4 ? 'File 2 of 3 · capture.rdw · ' : 'File 1 of 2 · capture.rdw · '), error);
        assert.match(error, /incomplete final spanned record/);
        assert.doesNotMatch(error, /workbench-captures/);
        assert.equal(await zip.getAttribute('href'), previous);
        console.log({format, size, peaks, progress});
        rmSync(path);
      }
    }
    if (hours === 4) {
      // The ordinary explicit-RDW path transfers byte arrays without a File.name.
      await direct.uncheck();
      await framing.selectOption('rdw');
      const broken = join(root, 'truncated.rdw');
      writeFileSync(broken, readFileSync(example('evidence89.rdw')).subarray(0, -1));
      await captures.setInputFiles([example('synthetic70.rdw'), broken]);
      await model.setInputFiles(example('evidence-model.json'));
      await mapping.setInputFiles(example('synthetic70-map.csv'));
      await observe(false);
      await runButton.click();
      await wait(page, '#announcement.error', 'offset 2664: truncated record body');
      const error = await page.locator('#announcement').textContent();
      assert.match(error, /^File 2 of 2 · truncated\.rdw · /);
      assert.doesNotMatch(error, /workbench-run/);
      assert.match(await page.evaluate(() => window.trace.last), /^Reading file 2 of 2 · truncated\.rdw · /);
    }
    await navigate('overview');
    await page.locator('#saved-report').setInputFiles(report);
    await wait(page, '#source-detail', 'Saved report');
    await checkOverview();
    assert.deepEqual(errors, []);
  } finally {
    clearInterval(timer);
    if (browser) await browser.close();
    if (server) server.kill();
    rmSync(root, {recursive:true, force:true});
  }
})().catch(error => {console.error(error); process.exitCode=1;});
