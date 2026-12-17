/* Exercise the local diagnostic through the Studio capture picker. */
const assert = require('node:assert/strict');
const {execFileSync, spawn} = require('node:child_process');
const {mkdtempSync, rmSync, readFileSync} = require('node:fs');
const {tmpdir} = require('node:os');
const {join, resolve} = require('node:path');
const {chromium} = require('playwright');

const project = resolve(__dirname, '..');
const python = process.env.COST_ANALYZER_TEST_PYTHON || 'python3';
const run = (...args) => execFileSync(python, args, {cwd: project});
const root = mkdtempSync(join(tmpdir(), 'studio-diagnosis-'));
const file = name => join(root, name);

(async () => {
  let browser, server;
  try {
    server = spawn(python, [join(project, 'start.py'), '--port', '0', '--no-browser', '--store', file('history')],
      {cwd: root, stdio: ['ignore', 'pipe', 'inherit']});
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
    browser = await chromium.launch({executablePath: process.env.COST_ANALYZER_TEST_BROWSER,
      headless: true, args: ['--no-proxy-server']});
    for (const viewport of [{width: 1440, height: 960}, {width: 390, height: 844}]) {
      const page = await browser.newPage({viewport});
      const errors = [];
      page.on('pageerror', error => errors.push(error.message));
      await page.goto(origin + '/');
      await page.getByLabel('Access code').fill(code);
      await page.getByRole('button', {name: 'Sign in'}).click();
      const studio = page.locator('#studio-ui');
      await studio.locator('main [data-act="nav:history"]').click();
      await studio.locator('#history-advanced summary').click();
      await studio.locator('#history-once').click();
      await page.waitForLoadState('networkidle');
      page.on('request', request => {
        if (!request.url().startsWith(origin + '/') || request.method() !== 'GET' ||
            request.url().includes('secret')) errors.push(request.url());
      });
      const choose = async input => {
        await page.locator('#guided-choose').click();
        await studio.locator('#history-files').setInputFiles(input);
        await studio.locator('#history-once').click();
        await page.locator('[data-panel=analyze]').waitFor();
      };
      const start = page.getByRole('button', {name: 'Diagnose SMF file'});
      const status = page.locator('#diagnose-status'), results = page.locator('#diagnose-results');
      const cancel = page.locator('#diagnose-cancel');
      const pick = async buffer => {
        await choose({name: 'secret.bin', mimeType: 'application/octet-stream', buffer});
        assert.equal(await results.textContent(), '');
        assert.equal(await status.textContent(), '');
      };
      const check = async pattern => {
        await start.click();
        await cancel.waitFor({state: 'hidden'});
        assert.match(await status.textContent(), pattern);
      };
      const download = async (name, expected) => {
        const [artifact] = await Promise.all([page.waitForEvent('download'),
          results.getByRole('button', {name}).click()]);
        assert.deepEqual(readFileSync(await artifact.path()), expected);
      };
      const sample = name => readFileSync(join(project, 'examples', name + '.rdw'));
      const cpu = sample('synthetic70'), usage = sample('evidence89');
      const whole = Buffer.concat([cpu, usage]);
      const frame = (bytes, flag = 0) => {
        const header = Buffer.from([0,0,flag,0]);
        header.writeUInt16BE(bytes.length + 4);
        return Buffer.concat([header, bytes]);
      };
      assert.ok(await start.isDisabled());
      await pick(whole);
      await check(/RDW .*60 logical records .*30,304 RDW bytes/);
      assert.match(await results.innerText(), /70\s+1\s+48[\s\S]*89\s+1\s+12/);
      run('-c', 'from examples.benchmark_framing import wrap; from pathlib import Path; import sys; ' +
        'p=Path(sys.argv[1]); p.write_bytes(Path("examples/synthetic70.rdw").read_bytes()+Path("examples/evidence89.rdw").read_bytes()); ' +
        'wrap(p,p.with_suffix(".sdw"),False); wrap(p,p.with_suffix(".bdw"),True)',file('whole'));
      for (const format of ['SDW','BDW']) {
        await pick(readFileSync(file('whole.' + format.toLowerCase())));
        await check(new RegExp(format + ' .*60 logical records .*60 spanned'));
        await download(/normalized/, whole);
      }
      const ambiguous = Buffer.from(cpu.subarray(0,604));
      ambiguous.writeUInt32BE(0x010f, 6);
      for (const [input, pattern] of [
        [frame(ambiguous), /Ambiguous/],
        [Buffer.alloc(0), /Empty/],
        [Buffer.from('504b0304','hex'), /ZIP/],
        [usage.subarray(0,-1), /Truncated.*offset 2664/],
        [cpu.subarray(4), /missing record descriptors.*Binary.*SITE RDW.*same control connection.*RETR/],
        [frame(cpu, 1), /Incomplete final/],
        [frame(cpu, 3), /Continuation/],
        [frame(cpu.subarray(0, 200)), /offset 4.*block boundary/],
        [Buffer.concat([frame(Buffer.alloc(65530),1), frame(Buffer.alloc(2),2)]), /65,535/]
      ]) {
        await pick(input);
        await check(pattern);
        if (/Truncated.*offset 2664/.test(await status.innerText())) assert.doesNotMatch(await status.innerText(), /SITE RDW/);
        assert.equal(await results.textContent(), '');
      }
      if (viewport.width > 400) {
        // A real File above the analysis cap, with records crossing 1 MiB reads.
        const other = Buffer.alloc(65000);
        cpu.copy(other,0,0,24);
        other[5] = 72;
        other.writeUInt16BE(other.length);
        const {writeFileSync, appendFileSync} = require('node:fs');
        writeFileSync(file('large'), whole);
        const chunk = Buffer.concat(Array(64).fill(other));
        for (let i = 0; i < 33; i++) appendFileSync(file('large'), chunk);
        await choose(file('large'));
        await page.evaluate(() => {
          document.querySelector('#diagnose-smf').click();
          document.querySelector('#diagnose-cancel').click();
        });
        assert.match(await status.textContent(), /canceled/);
        await check(/2,172 logical records/);
        assert.match(await status.textContent(), /128 MiB.*History.*site model.*8 GiB/);
        await download(/only 70-1/, whole);
        await start.click();
        await pick(cpu);
        await check(/48 logical records/);
      }
      await page.locator('#clear-session').click();
      assert.ok(await start.isDisabled());
      assert.equal(await status.textContent(), '');
      assert.equal(await results.textContent(), '');
      await page.close();
      assert.deepEqual(errors, []);
    }
    console.log('Native Studio diagnosis passed');
  } finally {
    await browser?.close();
    server?.kill();
    rmSync(root, {recursive: true, force: true});
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
