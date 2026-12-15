/* Browser acceptance through the hosted build's standard Overview and upload form. */
const openTool = require('./studio-navigation.cjs');
const assert = require('node:assert/strict');
const {execFileSync, spawn} = require('node:child_process');
const {mkdtempSync, rmSync, truncateSync, writeFileSync, readFileSync} = require('node:fs');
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
  let server, browser;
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
    await page.goto(`http://127.0.0.1:${port}/#analyze`);
    const ids = await page.locator('[id]').evaluateAll(nodes => nodes.map(node => node.id));
    assert.deepEqual(ids.filter((id, i) => ids.indexOf(id) !== i), [], 'Duplicate page IDs');
    const runButton = page.locator('#run-analysis');
    await page.waitForFunction(() => !document.querySelector('#run-analysis').disabled, null, {timeout: 65000});
    const captures = page.locator('#smf-files');
    const mapping = page.locator('[name=mapping]');
    const sizes = () => page.locator('#input-sizes').innerText();
    const workers = [];
    page.on('worker', worker => workers.push(worker.url()));
    await captures.setInputFiles([example('synthetic70.rdw'), example('evidence89.rdw')]);
    assert.match(await sizes(), /30,304 bytes .*support files · 0 bytes/);
    const sizedFile = (name, bytes) => {
      const file = join(root, name);
      writeFileSync(file, '');
      truncateSync(file, bytes);
      return file;
    };
    const one = sizedFile('one.csv', 1);
    const cap = sizedFile('limit.rdw', 128 * 1024 * 1024);
    await captures.setInputFiles(cap);
    await mapping.setInputFiles(sizedFile('map.csv', 32 * 1024 * 1024));
    assert.equal(await runButton.isEnabled(), true);
    assert.match(await sizes(), /134,217,728 bytes .*33,554,432 bytes/);
    await page.locator('[name=budget]').setInputFiles(one);
    assert.match(await sizes(), /33,554,433 bytes .*over limit/);
    assert.equal(await runButton.isDisabled(), true);
    await page.locator('[name=budget]').setInputFiles([]);
    assert.equal(await runButton.isEnabled(), true);
    await captures.setInputFiles([cap, one]);
    assert.match(await sizes(), /134,217,729 bytes .*over limit/);
    assert.equal(await runButton.isDisabled(), true);
    assert.match(await page.locator('#size-guidance').innerText(), /cost_analyzer.py .*Open saved report/);
    await page.locator('#analysis-form').evaluate(form => form.requestSubmit());
    assert.deepEqual(workers, []);
    {
      const hash = page.locator('#hash-files'), results = page.locator('#hash-results');
      await page.locator('#source-hashes summary').click();
      const big = sizedFile('large.bdw', 128 * 1024 * 1024 + 17);
      const first = example('synthetic70.rdw'), second = example('evidence89.rdw');
      const changed = join(root, 'synthetic70.rdw'), bytes = readFileSync(first);
      bytes[100] ^= 1;
      writeFileSync(changed, bytes);
      const archive = join(root, 'input.zip');
      run('-m', 'zipfile', '-c', archive, second);
      const sources = [first, changed, second, archive, big];
      await captures.setInputFiles(sources);
      await hash.click();
      await page.locator('#cancel-hash').click();
      assert.match(await page.locator('#hash-status').innerText(), /canceled/);
      await hash.click();
      await wait(page, '#hash-status', 'Calculation complete');
      const hashes = run('-c', `
import hashlib, sys
for path in sys.argv[1:]:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(65536):
            digest.update(block)
    print(digest.hexdigest())
`, ...sources).toString().trim().split(/\s+/);
      assert.deepEqual(await results.locator('li > p:first-of-type').allTextContents(), hashes);
      assert.notEqual(hashes[0], hashes[1]);
      assert.match(await results.innerText(), /Calculated only/);
      await results.locator('input').first().fill(hashes[0].toUpperCase());
      assert.match(await results.innerText(), /matches the supplied/);
      await results.locator('input').first().fill('1');
      assert.doesNotMatch(await results.innerText(), /matches the supplied/);
      assert.match(await results.innerText(), /64 hexadecimal/);
      await results.locator('input').nth(1).fill(hashes[0]);
      assert.match(await results.innerText(), /mismatch/);
      await captures.setInputFiles(first);
      assert.equal(await results.innerText(), '');
      await hash.click();
      await captures.setInputFiles(changed);
      assert.equal(await page.locator('#hash-status').textContent(), '');
      assert.equal(await hash.isEnabled(), true);
      await page.locator('#source-hashes summary').click();
    }
    await page.locator('#drop-zone').evaluate(zone => {
      const dataTransfer = new DataTransfer();
      dataTransfer.items.add(new File(['abc'], 'small.rdw'));
      zone.dispatchEvent(new DragEvent('drop', {dataTransfer}));
    });
    assert.match(await sizes(), /captures · 3 bytes .*33,554,432 bytes/);
    assert.equal(await runButton.isEnabled(), true);
    await page.locator('#clear-session').click();
    assert.match(await sizes(), /captures · 0 bytes .*support files · 0 bytes/);
    assert.equal(await page.locator('#size-guidance').isHidden(), true);
    const count = page.locator('#scan-rdw');
    const rows = (id = 'scan-counts') => page.locator('#' + id + ' tbody tr').evaluateAll(rows =>
      rows.map(row => Array.from(row.cells).filter(cell => !cell.querySelector("input")).map(cell => cell.textContent)));
    const scan = async (files, message) => {
      await captures.setInputFiles(files);
      assert.deepEqual(await rows(), []);
      assert.deepEqual(await rows("source-counts"), []);
      assert.equal(await page.locator("#writer-template").isHidden(), true);
      assert.deepEqual(await rows('writer-counts'), []);
      await count.press('Enter');
      await wait(page, '#scan-status', message);
    };
    const first = readFileSync(example('synthetic70.rdw'));
    const second = readFileSync(example('evidence89.rdw'));
    const file = (buffer, name = 'test.rdw') => ({buffer, name, mimeType: 'application/octet-stream'});
    await scan([file(first), file(second, 'second.rdw')], 'Count complete · 60 records · 30,304 bytes');
    assert.deepEqual(await rows(), [['70', '1', '48'], ['89', '1', '12']]);
    await page.locator('#source-details summary').press('Enter');
    assert.equal(await page.locator('#source-counts').isVisible(), true);
    assert.deepEqual(await rows('source-counts'), [
      ['1', 'test.rdw', '70', '1', '48', '27,456'],
      ['2', 'second.rdw', '89', '1', '12', '2,848']
    ]);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    const writers = () => rows('writer-counts');
    assert.deepEqual((await writers()).map(row => row.slice(0, 3)), [
      ['DM01', '16', 'Unchecked'], ['DM02', '16', 'Unchecked'], ['DM03', '16', 'Unchecked']
    ]);
    const workerCount = workers.length;
    const map = readFileSync(example('synthetic70-map.csv'), 'utf8');
    const changeMap = async (text, status) => {
      await mapping.setInputFiles(file(Buffer.from(text), 'map.csv'));
      await wait(page, '#writer-status', status);
    };
    const templateButton = page.locator('#writer-template');
    const [templateDownload] = await Promise.all([page.waitForEvent('download'), templateButton.press('Enter')]);
    assert.equal(templateDownload.suggestedFilename(), 'sid-map-template.csv');
    const template = readFileSync(await templateDownload.path(), 'utf8');
    assert.equal(template, 'sid,cpc,lpar\r\nDM01,,\r\nDM02,,\r\nDM03,,\r\n');
    await changeMap(template, 'Cannot check the SID map');
    assert.deepEqual((await writers()).map(row => row[2]), Array(3).fill('Unchecked'));
    const completed = template.replace(/^(DM0[123]),,/gm, (_, sid) =>
      map.split(/\r?\n/).find(line => line.startsWith(sid + ',')));
    await changeMap(completed, '0 unmapped 70-1 records · 0 unused');
    assert.deepEqual(await writers(), [
      ['DM01', '16', 'Mapped', 'CPC-A', 'DEMOA1'],
      ['DM02', '16', 'Mapped', 'CPC-A', 'DEMOA2'],
      ['DM03', '16', 'Mapped', 'CPC-B', 'DEMOB1']
    ]);
    await changeMap(map.replace('DM03', 'DM04'), '16 unmapped 70-1 records · 1 unused');
    assert.deepEqual((await writers()).slice(2), [
      ['DM03', '16', 'Missing', '—', '—'], ['DM04', '0', 'Unused', 'CPC-B', 'DEMOB1']
    ]);
    for (const invalid of [map.replace('DM03', 'DM01'), map.replace('DM01', '"DM01"'),
      map.replace('DM03', '"DM01"'), map.replace('DEMOA1', '""')]) {
      await changeMap(invalid, 'Cannot check the SID map. Use unquoted');
      assert.deepEqual((await writers()).map(row => row[2]), Array(3).fill('Unchecked'));
    }
    assert.equal(workers.length, workerCount);
    await mapping.setInputFiles(example('synthetic70-map.csv'));
    await scan(file(second), 'Count complete');
    await wait(page, '#writer-status', 'No 70-1 records');
    assert.deepEqual(await writers(), []);
    assert.equal(await templateButton.isHidden(), true);
    const blank = Buffer.from(first.subarray(0, first.readUInt16BE()));
    for (const byte of [0x7e, 0x4e, 0x60, 0x7c, 0x6b, 0x7f]) { // = + - @ , "
      const unsafe = Buffer.from(blank);
      unsafe[14] = byte;
      await scan(file(Buffer.concat([blank, unsafe])), 'Count complete');
      assert.equal(await templateButton.isHidden(), true);
      assert.match(await page.locator('#template-status').innerText(), /unavailable/);
    }
    for (const [sid, separator] of [[';=1;', 0x5e], ['|=1|', 0x4f]]) {
      const unsafe = Buffer.from(blank);
      unsafe.set([separator, 0x7e, 0xf1, separator], 14);
      await scan(file(Buffer.concat([blank, unsafe])), 'Count complete');
      await wait(page, '#writer-status', '1 unmapped 70-1 record · 2 unused');
      assert.deepEqual((await writers()).filter(row => row[2] !== 'Unused').map(row => row[0]), ['DM01', sid].sort());
      assert.equal(await templateButton.isHidden(), true);
      assert.match(await page.locator('#template-status').innerText(), /unavailable/);
    }
    blank.fill(0x40, 14, 18);
    for (const [byte, char] of [[0x41, '\u00a0'], [0xca, '\u00ad']]) {
      const invisible = Buffer.from(blank);
      invisible.set([0xc4, byte, 0xf0, 0xf1], 14);
      await mapping.setInputFiles(file(Buffer.from(map.replace('DM01', 'D' + char + '01')), 'map.csv'));
      await scan(file(invisible), 'Count complete');
      await wait(page, '#writer-status', '1 unmapped 70-1 record · 3 unused');
      assert.deepEqual((await writers())[0].slice(0, 3), ['Blank or invalid', '1', 'Missing']);
    }
    await mapping.setInputFiles(example('synthetic70-map.csv'));
    await scan(file(blank), 'Count complete');
    assert.equal(await templateButton.isHidden(), true);
    await wait(page, '#writer-status', '1 unmapped 70-1 record · 3 unused');
    assert.deepEqual((await writers())[0].slice(0, 3), ['Blank or invalid', '1', 'Missing']);
    await mapping.setInputFiles([]);
    await wait(page, '#writer-status', 'Select a SID map');
    assert.deepEqual((await writers())[0].slice(0, 3), ['Blank or invalid', '1', 'Unchecked']);
    await page.locator('#clear-session').click();
    assert.deepEqual(await writers(), []);
    assert.equal(await page.locator('#writer-status').innerText(), '');
    assert.equal(await page.locator('#framing').inputValue(), 'auto');
    await scan([file(first), file(second.subarray(0, -1), 'second.rdw'), file(second.subarray(-1), 'tail')], 'File 2 · second.rdw at byte offset 2664: Truncated');
    assert.deepEqual(await rows('source-counts'), []);
    assert.equal(await page.locator('#scan-results').isHidden(), true);
    assert.deepEqual(await rows(), []);
    const blocked = Buffer.concat([Buffer.alloc(4), first]);
    blocked.writeUInt16BE(blocked.length);
    await scan(file(blocked), 'Count complete · 48 records');
    assert.deepEqual(await rows(), [['70', '1', '48']]);
    assert.match(await page.locator('#scan-status').innerText(), /BDW/);
    // The following raw RDW checks include synthetic headers without dates
    // and deliberately reject the same physical block accepted by Auto.
    await page.getByText("Framing and site inputs", {exact: true}).click();
    await page.locator('#framing').selectOption('rdw');
    await page.getByText("Framing and site inputs", {exact: true}).click();
    const inspect = page.locator('#inspect-rmf');
    await inspect.press('Space');
    const measurements = () => rows('measurement-table');
    const siteModel = page.locator('[name=model]');
    const slots = () => rows('slot-table');
    assert.deepEqual(await slots(), []);
    const setModel = config => siteModel.setInputFiles(file(Buffer.from(JSON.stringify(config)), 'model.json'));
    await mapping.setInputFiles(example('synthetic70-map.csv'));
    assert.deepEqual(await slots(), []);
    await siteModel.setInputFiles(example('evidence-model.json'));
    await scan(file(first), 'Count complete');
    assert.deepEqual((await slots()).map(row => row[3]), Array(3).fill('16 / 16'));
    const missingStart = Buffer.concat([first.subarray(0, 13728), first.subarray(14332)]);
    await scan(file(missingStart), 'Count complete');
    assert.deepEqual((await slots())[0], ['DM01', 'CPC-A', 'DEMOA1', '15 / 16', '1', '2025-01-10 10:00:00']);
    const repeated = () => rows('repeat-table');
    const original25 = first.subarray(13728, 14332);
    const changed25 = Buffer.from(original25);
    const lacOffset = changed25.readUInt32BE(36) + 36;
    assert.equal(changed25.readUInt32BE(lacOffset), 97);
    changed25.writeUInt32BE(98, lacOffset);
    const pairEvidence = ['DM01', '2025-01-10 10:00:00', '1', 'test.rdw', '13728', '97', '900000',
      '2', 'test.rdw', '0'];
    await scan([file(first), file(original25)], '49 records');
    assert.deepEqual(await repeated(), [['Matching LAC and duration', ...pairEvidence, '97', '900000']]);
    assert.equal((await slots())[0][3], '16 / 16');
    await scan([file(first), file(changed25)], '49 records');
    assert.deepEqual(await repeated(), [['LAC conflict', ...pairEvidence, '98', '900000']]);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    const longer = Buffer.from(original25);
    longer.writeUInt32BE(0x1501000f, longer.readUInt32BE(28) + 18);
    await scan([file(first), file(longer)], '49 records');
    assert.deepEqual(await repeated(), [['Duration differs', ...pairEvidence, '97', '901000']]);
    await scan([file(missingStart), file(Buffer.concat(Array(52).fill(first.subarray(0, 604))))], '99 records');
    assert.equal((await repeated()).length, 40);
    assert.match(await page.locator('#repeat-status').innerText(), /Matching LAC and duration · 52/);
    assert.equal((await slots())[0][3], '15 / 16');
    const config = JSON.parse(readFileSync(example('evidence-model.json')));
    for (const change of [{start: '2025-02-30T08:00:00'}, {end: config.start}, {interval_minutes: 7},
      {cpcs: {'CPC-A': ['DEMOA1']}}, {end: '2099-01-01T00:00:00'}]) {
      await setModel({...config, ...change});
      assert.deepEqual(await slots(), []);
      await scan(file(first), 'Count complete');
      assert.deepEqual(await slots(), []);
      assert.match(await page.locator('#slot-status').innerText(), /Check the site model|Over 350,000 expected/);
      assert.equal((await measurements()).length, 3);
    }
    await mapping.setInputFiles([]);
    await siteModel.setInputFiles([]);
    const registrations = () => rows('scan-registration-table');
    const registrationStatus = () => page.locator('#registration-status').innerText();
    await scan(file(second), '12 records');
    assert.ok(await page.locator('#measurement-results #scan-registration-table tbody').isVisible());
    assert.equal(await page.locator('#registration-table').textContent(), '');
    assert.deepEqual(await registrations(), [
      ['DM01', 'DM01SYS', '4', '0', '—', '—'],
      ['DM02', 'DM02SYS', '2', '2', '—', '—'],
      ['DM03', 'DM03SYS', '2', '2', '—', '—']
    ]);
    assert.match(await registrationStatus(), /Observed hours only/);
    await setModel(config);
    assert.deepEqual(await registrations(), []);
    await scan([file(first), file(second)], '60 records');
    assert.deepEqual(await registrations(), [
      ['DM01', 'DM01SYS', '4', '0', '0', '—'],
      ['DM02', 'DM02SYS', '2', '2', '0', '—'],
      ['DM03', 'DM03SYS', '2', '2', '0', '—']
    ]);
    const emptyHour = second.subarray(264, 448);
    const minusEmpty = Buffer.concat([second.subarray(0, 264), second.subarray(448)]);
    await scan(file(minusEmpty), '11 records');
    assert.deepEqual((await registrations())[1], ['DM02', 'DM02SYS', '2', '1', '1', '2025-01-10 08:00:00']);
    await scan([file(second), file(emptyHour)], '13 records');
    assert.deepEqual(await registrations(), []);
    assert.match(await registrationStatus(), /Repeated.*DM02.*08:00/);
    const invalid89 = Buffer.from(emptyHour);
    invalid89.writeUInt32BE(0, 36);
    await scan([file(minusEmpty), file(invalid89)], '12 records');
    assert.deepEqual(await rows(), [['89', '1', '12']]);
    assert.deepEqual(await registrations(), []);
    assert.match(await registrationStatus(), /Unreadable/);
    const partial89 = Buffer.from(emptyHour);
    partial89.writeUInt32BE(8 * 360000 + 1, partial89.readUInt32BE(28) + 20);
    await scan(file(partial89), 'Count complete');
    assert.deepEqual(await registrations(), []);
    assert.match(await registrationStatus(), /unsupported interval/);
    await setModel({...config, start: '2025-01-10T09:00', end: '2025-01-10T10:00'});
    await scan(file(minusEmpty), '11 records');
    assert.deepEqual((await registrations())[1], ['DM02', 'DM02SYS', '0', '1', '0', '—']);
    assert.match(await registrationStatus(), /8 hours outside/);
    await scan(file(emptyHour), 'Count complete');
    assert.match(await registrationStatus(), /1 hour outside/);
    await setModel({...config, end: '2099-01-01T00:00'});
    await scan(file(second), '12 records');
    assert.deepEqual(await registrations(), []);
    assert.match(await registrationStatus(), /350,000 expected/);
    await setModel({...config, registration_systems: Array(2).fill(config.registration_systems[0])});
    await scan(file(second), '12 records');
    assert.deepEqual(await registrations(), []);
    assert.match(await registrationStatus(), /unique registration_systems/);
    await siteModel.setInputFiles([]);
    const sample = offset => first.subarray(offset, offset + first.readUInt16BE(offset));
    const damaged = Buffer.from(sample(0));
    damaged[18] = 0;
    await scan([file(sample(5148)), file(Buffer.concat([sample(0), sample(1716), sample(0), damaged]))], '5 records');
    assert.deepEqual(await rows(), [['70', '1', '5']]);
    assert.deepEqual(await measurements(), [
      ['DM01', '4', '3', '2025-01-10 08:00:00', '2025-01-10 08:45:00', '15 min, 30 min', '900,000', '900,000']
    ]);
    assert.match(await page.locator('#measurement-status').innerText(), /4 decoded measurements .*1 unreadable/);
    await scan(file(second), 'Count complete');
    assert.deepEqual(await measurements(), []);
    assert.deepEqual(await repeated(), []);
    assert.match(await page.locator('#measurement-status').innerText(), /No usable/);
    await inspect.uncheck();
    assert.deepEqual(await rows(), []);
    assert.equal(await page.locator('#measurement-results').isHidden(), true);
    // Header bit 1 marks a subtype. Version bits alone do not.
    const header = (type, flags, size = 24) => {
      const bytes = Buffer.alloc(size);
      bytes.writeUInt16BE(size);
      bytes[4] = flags;
      bytes[5] = type;
      if (size >= 24) bytes.writeUInt16BE(42, 22);
      return bytes;
    };
    const headers = Buffer.concat([header(110, 0x40), header(0, 0x1e), header(0, 0x1e, 18), header(30, 0)]);
    await scan(file(headers), 'Count complete · 4 records');
    assert.deepEqual(await rows(), [['0', '—', '2'], ['30', '42', '1'], ['110', '42', '1']]);
    const engine = require('../browser/smf-engine.js');
    const inventory = engine.decode(headers, 'rdw');
    assert.deepEqual(inventory.inventory, {'0': 2, '30-42': 1, '110-42': 1});
    assert.equal(inventory.errorCount, 0);
    const shortSubtype = header(110, 0x40, 18);
    await scan(file(shortSubtype), 'Short SMF header');
    assert.equal(engine.decode(shortSubtype, 'rdw').errorCount, 1);
    const unique = Buffer.alloc(4097 * 24);
    for (let i = 0; i <= 4096; i++) {
      first.copy(unique, 24 * i, 0, 24);
      unique.writeUInt16BE(24, 24 * i);
      unique.writeUInt16BE(i, 24 * i + 22);
    }
    const many = file(unique.subarray(0, 2049 * 24));
    await scan([many, many], 'Count complete · 4,098 records');
    assert.deepEqual(await rows('source-counts'), []);
    assert.match(await page.locator('#source-counts').textContent(), /unavailable above 4,096/);
    assert.deepEqual((await rows())[0], ['70', '0', '2']);
    for (const [bytes, text] of [
      [first.subarray(0, -1), 'byte offset 26948: Truncated'],
      [Buffer.alloc(0), 'Empty file'], [Buffer.from([0, 5, 0, 0, 1]), 'Invalid RDW length'],
      [Buffer.from([0, 6, 0, 0, 4, 70]), 'Short SMF header'],
      [Buffer.from([0, 6, 1, 0, 0, 0]), 'Invalid RDW flags'],
      [Buffer.from([0, 6, 0, 1, 0, 0]), 'Invalid RDW flags'],
      [Buffer.from('PK\x03\x04'), 'Extract the ZIP'], [blocked, 'Possible BDW'],
      [unique, '4,096 type and subtype']
    ]) {
      await scan(file(bytes), text);
      assert.deepEqual(await rows(), []);
    }
    for (let i = 0; i <= 4096; i++) {
      unique.writeUInt16BE(1, 24 * i + 22);
      Buffer.from(String(i).padStart(4, '0')).forEach((byte, j) => unique[24 * i + 14 + j] = byte + 0xc0);
    }
    await scan(file(unique), '4,096 writer IDs');
    assert.deepEqual(await writers(), []);
    // The first descriptor after the long filler crosses the 1 MiB boundary.
    const filler = Buffer.alloc(65535);
    filler.writeUInt16BE(filler.length);
    const tail = Buffer.alloc(14 + 65535);
    tail.writeUInt16BE(32768);
    tail.writeUInt16BE(tail.length - 32768, 32768);
    const split = Buffer.concat([...Array(15).fill(filler), tail, first]);
    assert.equal(split.length - first.length, 1024 * 1024 - 2);
    await scan(file(split), 'Count complete · 65 records');
    assert.deepEqual(await rows(), [['0', '—', '17'], ['70', '1', '48']]);

    const keep = key => page.getByRole('checkbox', {name: 'Keep SMF ' + key, exact: true});
    const extract = page.locator('#subset-download');
    const subsetDownloads = [];
    page.on('download', item => {
      if (item.suggestedFilename() === 'selected-records.rdw') subsetDownloads.push(item);
    });
    const verifySubset = async expected => {
      const [item] = await Promise.all([page.waitForEvent('download'), extract.press('Enter')]);
      assert.equal(item.suggestedFilename(), 'selected-records.rdw');
      assert.deepEqual(readFileSync(await item.path()), expected);
    };
    await keep('70-1').press('Space');
    await verifySubset(first); // descriptor crosses the chunk boundary
    const other = header(70, 0);
    await scan(file(Buffer.concat([other, first, other])), '50 records');
    await keep('70-42').check();
    await verifySubset(Buffer.concat([other, other]));
    await extract.evaluate(button => {
      button.click();
      const input = document.querySelector('#smf-files');
      const replacement = new DataTransfer();
      replacement.items.add(new File(['changed'], input.files[0].name));
      input.files = replacement.files;
      input.dispatchEvent(new Event('change', {bubbles: true}));
    });
    assert.equal(await extract.isHidden(), true);
    assert.equal(await page.locator('#scan-status').innerText(), '');
    const oracle = join(root, 'committee-subset.rdw');
    run('filter_rdw.py', example('committee.rdw'), '--keep', '70-1', '89-1', '--out', oracle);
    const expectedSubset = readFileSync(oracle);
    assert.equal(expectedSubset.length, 24288);
    await scan(example('committee.rdw'), '200 records');
    assert.equal(await extract.isDisabled(), true);
    await keep('70-1').check();
    await keep('89-1').check();
    await wait(page, '#subset-status', 'Keep 40 records · 24,288 bytes · omit 160 records');
    assert.deepEqual(await rows('subset-omitted'), [['30', '2', 'Job/STC', '64'], ['72', '3', 'WLM', '96']]);
    await verifySubset(expectedSubset);
    await keep('70-1').uncheck();
    await keep('89-1').uncheck();
    assert.equal(await extract.isDisabled(), true);
    // Same name, reversed type order, duplicate records and over 128 MiB of omitted input.
    await page.setViewportSize({width: 1280, height: 900});
    await captures.setInputFiles([file(second), file(first), file(second)]);
    await captures.evaluate(input => {
      const transfer = new DataTransfer();
      const record = new Uint8Array(32768);
      record[0] = 128;
      record[5] = 255;
      const block = new Blob(Array(32).fill(record));
      transfer.items.add(input.files[0]);
      transfer.items.add(new File(Array(129).fill(block), input.files[0].name));
      transfer.items.add(input.files[1]);
      transfer.items.add(input.files[2]);
      input.files = transfer.files;
      input.dispatchEvent(new Event('change', {bubbles: true}));
    });
    await count.click();
    await wait(page, '#scan-status', '4,200 records');
    await keep('255').check();
    await wait(page, '#subset-status', 'Over 128 MiB');
    assert.equal(await extract.isDisabled(), true);
    await keep('255').uncheck();
    await keep('89-1').check();
    await keep('70-1').check();
    await verifySubset(Buffer.concat([second, first, second]));
    await extract.evaluate(button => {
      const status = document.querySelector('#scan-status');
      const observer = new MutationObserver(() => {
        if (status.textContent.includes('bytes read')) {
          observer.disconnect();
          document.querySelector('#cancel-scan').click();
        }
      });
      observer.observe(status, {childList: true});
      button.click();
    });
    await wait(page, '#scan-status', 'Extraction canceled');
    assert.equal(await extract.isHidden(), true);
    const mutable = join(root, 'mutable.rdw');
    writeFileSync(mutable, second);
    await scan([example('synthetic70.rdw'), mutable], '60 records');
    await keep('70-1').check();
    truncateSync(mutable, second.length - 1);
    await extract.click();
    await wait(page, '#scan-status', 'Extraction failed');
    assert.equal(await extract.isHidden(), true);
    assert.equal(subsetDownloads.length, 4);
    await page.setViewportSize({width: 390, height: 844});

    const large = process.env.COST_ANALYZER_LARGE_SCAN === '1';
    run('-c', `from examples.benchmark_month_capture import make_inputs
from pathlib import Path
import sys
make_inputs(Path(sys.argv[1]), ${large ? '96,34' : '4,4'}, 5, True)`, root);
    const capture = join(root, 'capture.rdw');
    await scan(capture, large ? '42,432 records · 144,712,704 bytes' : '208 records · 156,416 bytes');
    assert.deepEqual(await rows(), [['70', '1', large ? '39,168' : '192'], ['89', '1', large ? '3,264' : '16']]);
    assert.equal((await writers()).length, large ? 34 : 4);
    assert.ok((await writers()).every(row => row[1] === (large ? '1,152' : '48')));
    assert.equal(await runButton.isDisabled(), large);
    if (!large) await captures.setInputFiles(file(split));
    await page.evaluate(() => {
      const status = document.querySelector('#scan-status');
      const observer = new MutationObserver(() => {
        if (status.textContent.includes('bytes read')) {
          observer.disconnect();
          document.querySelector('#cancel-scan').click();
        }
      });
      observer.observe(status, {childList: true});
    });
    await count.click();
    await wait(page, '#scan-status', 'Count canceled');
    assert.deepEqual(await rows(), []);
    await page.locator('#clear-session').click();
    assert.equal(await count.isDisabled(), true);
    assert.equal(await page.locator('#scan-status').innerText(), '');
    console.log(`RDW count, validation and cancellation passed (${large ? 'large' : 'small'} benchmark).`);
    const warning = page.locator('#pending-inputs');
    const navigate = view => openTool(page, view);
    const original = [file(first, 'synthetic70.rdw'), file(second, 'evidence89.rdw')];
    await captures.setInputFiles(original);
    await mapping.setInputFiles(file(Buffer.from(completed), 'synthetic70-map.csv'));
    await page.locator('[name=model]').setInputFiles(example('evidence-model.json'));
    await runButton.click();
    await wait(page, '#contributors', '155 = 100 + 55 MSU');
    assert.equal(await warning.isVisible(), false);
    const zip = page.locator('#zip-download');
    const oldUrl = await zip.getAttribute('href');
    const trace = page.locator('#trace-run');
    await page.locator('#trace-panel summary').press('Enter');
    assert.ok(await trace.isDisabled());
    await page.selectOption('#lpar', 'DEMOA1');
    await page.selectOption('#hour', '2025-01-10T10:00:00');
    await trace.press('Enter');
    await page.locator('#trace-cancel').press('Enter');
    await wait(page, '#trace-status', 'canceled');
    await trace.press('Enter');
    await wait(page, '#trace-status', 'Mean LAC 100 MSU');
    assert.deepEqual(await rows('trace-records'), [97,99,101,103].map((value, i) =>
      ['1','synthetic70.rdw',String(13728 + i * 1716),'DM01','2025-01-10 10:' + ['00','15','30','45'][i] + ':00','900',String(value),'Counted']));
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await page.selectOption('#hour', '2025-01-10T09:00:00');
    assert.deepEqual(await rows('trace-records'), []);
    await trace.press('Enter');
    await page.selectOption('#lpar', '');
    await page.selectOption('#hour', '2025-01-10T10:00:00');
    assert.ok(await trace.isDisabled());
    assert.deepEqual(await rows('trace-records'), []);
    await navigate('analyze');
    await scan(example('committee.rdw'), '200 records');
    await keep('70-1').check();
    await keep('89-1').check();
    await verifySubset(expectedSubset);
    assert.equal(await warning.isVisible(), true);
    assert.equal(await zip.getAttribute('href'), oldUrl);
    await page.locator('#restore-inputs').click();
    assert.equal(await extract.isHidden(), true);
    await mapping.dispatchEvent('cancel', {bubbles: true});
    assert.equal(await warning.isVisible(), false);
    await mapping.setInputFiles(example('synthetic70-map.csv'));
    assert.equal(await warning.isVisible(), true);
    await page.locator('#restore-inputs').click();
    assert.equal(await warning.isVisible(), false);
    await page.locator('#pricing-details summary').click();
    await page.locator('[name=historical]').check();
    assert.equal(await warning.isVisible(), true);
    await page.locator('[name=historical]').uncheck();
    assert.equal(await warning.isVisible(), false);
    await page.locator('[name=job_hours]').fill('2025-01-10T14:00:00');
    assert.equal(await warning.isVisible(), true);
    await page.locator('#restore-inputs').click();
    await captures.setInputFiles([original[0], file(second.subarray(0, -1), 'evidence89.rdw')]);
    await runButton.click();
    await page.waitForSelector('#announcement.error');
    await navigate('overview');
    assert.match(await warning.innerText(), /last successful analysis .*evidence89.rdw/);
    await wait(page, '#contributors', '155 = 100 + 55 MSU');
    await navigate('reports');
    assert.equal(await warning.isVisible(), true);
    assert.equal(await zip.getAttribute('href'), oldUrl);
    const [download] = await Promise.all([page.waitForEvent('download'), zip.click()]);
    const reportPath = join(root, 'report.zip');
    await download.saveAs(reportPath);
    await page.locator('#restore-inputs').click();
    assert.equal(await warning.isVisible(), false);
    await navigate('analyze');
    await page.getByText("Framing and site inputs", {exact: true}).click();
    await page.locator('#framing').selectOption('rdw');
    await runButton.click();
    await page.locator('#cancel-run').click();
    await wait(page, '#announcement', 'canceled');
    assert.equal(await warning.isVisible(), true);
    await captures.setInputFiles([...original, file(original25, 'synthetic70.rdw')]);
    await runButton.click();
    await page.waitForFunction(url => document.querySelector('#zip-download').href !== url, oldUrl, {timeout: 65000});
    assert.equal(await warning.isVisible(), false);
    await wait(page, '#contributors', '155 = 100 + 55 MSU');
    await page.selectOption('#lpar', 'DEMOA1');
    await page.selectOption('#hour', '2025-01-10T10:00:00');
    await trace.press('Enter');
    await wait(page, '#trace-status', '4 distinct starts · Mean LAC 100 MSU');
    assert.deepEqual((await rows('trace-records')).at(-1),
      ['3', 'synthetic70.rdw', '0', 'DM01', '2025-01-10 10:00:00', '900', '97', 'Duplicate']);
    await navigate('analyze');
    const paths = ['synthetic70.rdw', 'evidence89.rdw'].map(name => join(root, name));
    writeFileSync(paths[0], first);
    writeFileSync(paths[1], second);
    await captures.setInputFiles(paths);
    assert.deepEqual(await rows('trace-records'), []);
    assert.ok(await trace.isDisabled());
    await runButton.click();
    await page.locator('#modeled').waitFor({state: 'visible', timeout: 65000});
    await page.selectOption('#lpar', 'DEMOA1');
    await page.selectOption('#hour', '2025-01-10T10:00:00');
    const priorZip = await zip.getAttribute('href');
    const editedCapture = Buffer.from(first);
    changed25.copy(editedCapture, 13728);
    writeFileSync(paths[0], editedCapture);
    await trace.press('Enter');
    await wait(page, '#trace-status', 'rerun the analysis');
    assert.ok(await trace.isEnabled());
    assert.deepEqual(await rows('trace-records'), []);
    assert.equal(await zip.getAttribute('href'), priorZip);
    await navigate('analyze');
    await page.locator('#framing').selectOption('auto');
    const block = Buffer.concat([Buffer.from([2, 96, 0, 0]), changed25]);
    // Make the outer frame's date valid as well as the inner record's time.
    block.writeUInt32BE(0x0083001f, 10);
    await captures.setInputFiles([...original, file(block, 'ambiguous.bdw')]);
    await runButton.click();
    await page.waitForSelector('#announcement.error');
    assert.match(await page.locator('#announcement').innerText(), /Ambiguous framing/);
    assert.equal(await zip.getAttribute('href'), priorZip);
    assert.equal(await warning.isVisible(), true);
    // Explicit RDW accepts this single outer record, but trace must still
    // refuse to attribute readings to an ambiguous source.
    await page.locator('#framing').selectOption('rdw');
    await runButton.click();
    await page.locator('#modeled').waitFor({state: 'visible', timeout: 65000});
    await page.selectOption('#lpar', 'DEMOA1');
    await page.selectOption('#hour', '2025-01-10T10:00:00');
    await trace.press('Enter');
    await wait(page, '#trace-status', 'File 3 may contain a BDW block');
    assert.deepEqual(await rows('trace-records'), []);
    await navigate('analyze');
    await page.locator('#framing').selectOption('rdw');
    writeFileSync(paths[0], first);
    truncateSync(paths[1], second.length - 1);
    await captures.setInputFiles(paths);
    assert.match(await sizes(), /30,303 bytes/);
    assert.equal(await warning.isVisible(), true);
    await runButton.click();
    await page.waitForSelector('#announcement.error');
    assert.equal(await warning.isVisible(), true);
    await page.locator('#saved-report').setInputFiles(reportPath);
    await wait(page, '#source-detail', 'Saved report');
    await wait(page, '#trace-status', 'unavailable in saved reports');
    assert.ok(await trace.isDisabled());
    assert.equal(await warning.isVisible(), false);
    assert.equal(await zip.isVisible(), false);
    await navigate('analyze');
    await captures.setInputFiles(original);
    assert.match(await warning.innerText(), /saved report/);
    await page.locator('#clear-session').click();
    assert.equal(await warning.isVisible(), false);
    console.log('Pending inputs, original ZIP, recovery and saved replacement passed.');
    await navigate('overview');
    await page.locator('#digest-panel summary').click();
    const hashedFile = page.locator('#digest-file');
    const expected = page.locator('#digest-expected');
    const calculate = page.locator('#digest-check');
    const openChecked = page.locator('#digest-open');
    const digestValue = page.locator('#digest-value');
    const sha256 = path => run('-c', 'import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())', path).toString().trim();
    const verify = async path => {
      await hashedFile.setInputFiles(path);
      assert.equal(await openChecked.isDisabled(), true);
      assert.equal(await digestValue.innerText(), '');
      await calculate.click();
      await wait(page, '#digest-value', sha256(path));
      assert.equal(await digestValue.innerText(), sha256(path));
    };
    await verify(reportPath);
    await wait(page, '#digest-status', 'Calculated only');
    await expected.fill('abc');
    assert.equal(await openChecked.isDisabled(), true);
    await expected.fill(sha256(reportPath).toUpperCase());
    await wait(page, '#digest-status', 'matches the supplied value');
    await openChecked.click();
    await wait(page, '#contributors', '155 = 100 + 55 MSU');
    await navigate('reports');
    const [usageDownload] = await Promise.all([page.waitForEvent('download'), page.locator('#usage-download').click()]);
    const usagePath = join(root, 'usage.json');
    await usageDownload.saveAs(usagePath);
    await navigate('overview');
    await expected.fill(sha256(usagePath));
    await verify(usagePath);
    await wait(page, '#digest-status', 'matches the supplied value');
    await hashedFile.dispatchEvent('cancel');
    assert.equal(await openChecked.isEnabled(), true);
    const padded = join(root, 'padded.json');
    writeFileSync(padded, readFileSync(usagePath, 'utf8') + ' ');
    await verify(padded);
    await wait(page, "#digest-status", "mismatch");
    assert.equal(await openChecked.isDisabled(), true);
    await expected.fill(sha256(padded));
    assert.equal(await openChecked.isEnabled(), true);
    writeFileSync(padded, readFileSync(usagePath, 'utf8') + '  ');
    await hashedFile.setInputFiles(padded);
    assert.equal(await openChecked.isDisabled(), true);
    assert.equal(await digestValue.innerText(), '');
    assert.equal(await page.locator('#digest-status').innerText(), '');
    await calculate.click();
    await wait(page, '#digest-value', sha256(padded));
    await wait(page, '#digest-status', 'mismatch');
    assert.equal(await openChecked.isDisabled(), true);
    assert.equal(await page.locator('#source-name').innerText(), 'report.zip');
    await expected.fill('');
    await wait(page, '#digest-status', 'Calculated only');
    await openChecked.click();
    await wait(page, '#source-name', 'padded.json');
    await wait(page, '#contributors', '155 = 100 + 55 MSU');
    await hashedFile.setInputFiles(sizedFile('large.zip', 128 * 1024 * 1024 + 1));
    await calculate.click();
    await wait(page, '#digest-status', '128 MiB');
    assert.equal(await openChecked.isDisabled(), true);
    assert.equal(await page.locator('#source-name').innerText(), 'padded.json');
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    console.log('Exact ZIP and usage SHA-256, mismatch, absent digest and size limit passed.');
    // Export through the ordinary saved-report reader, then compare without opening either copy.
    const late = name => join(root, name);
    run('examples/make_late_input_demo.py', root);
    const exportLate = async (name, files) => {
      const archive = late(name + '.zip'), path = late(name + '.json');
      run('cost_analyzer.py', ...files.map(late), '--model', late('contributors-model.json'),
        '--map', late('contributors-map.csv'), '--activity', late('contributors-activity.csv'), '--out', archive);
      await page.locator('#saved-report').setInputFiles(archive);
      await wait(page, '#source-name', name + '.zip');
      await navigate('reports');
      const [download] = await Promise.all([page.waitForEvent('download'), page.locator('#usage-download').click()]);
      await download.saveAs(path);
      await navigate('overview');
      return path;
    };
    const partial = await exportLate('partial', ['without-boundary-day.rdw']);
    const full = await exportLate('full', ['without-boundary-day.rdw', 'late-boundary-day.rdw']);
    const hour = await page.locator('#hour').inputValue();
    await page.locator('#coverage-panel summary').click();
    const compare = async (before, after, message = 'Day-2 usage months') => {
      await page.locator('#coverage-before').setInputFiles(before);
      assert.deepEqual(await rows('coverage-summary'), []);
      await page.locator('#coverage-after').setInputFiles(after);
      await page.locator('#coverage-run').click();
      await wait(page, '#coverage-status', message);
    };
    const targetRows = async () => (await rows('coverage-summary')).filter(row => row[1] === 'CPC-A' && row[2] === 'DEMO-PRODUCT');
    await compare(partial, full);
    assert.deepEqual(await targetRows(), [
      ['2024-01', 'CPC-A', 'DEMO-PRODUCT', '732', '744', '12', '0', '0'],
      ['2024-02', 'CPC-A', 'DEMO-PRODUCT', '684', '696', '12', '0', '0']
    ]);
    assert.ok((await rows('coverage-changes')).some(row => row[3] === '2024-02-01 22:00' && row[4] === 'Regained' && row[5] === '—' && +row[6] === 100));
    await compare(full, partial);
    assert.deepEqual((await targetRows()).map(row => row.slice(-3)), [['0','12','0'], ['0','12','0']]);
    const changed = JSON.parse(readFileSync(full));
    for (const time of ['2024-01-02T00:00:00', '2024-02-01T12:00:00']) {
      const point = changed.hours.find(item => item.cpc === 'CPC-A' && item.hour === time);
      point.active_product_lpars['DEMO-PRODUCT'] = [];
      point.product_means['DEMO-PRODUCT'] = '0';
    }
    const edited = late('edited.json');
    writeFileSync(edited, JSON.stringify(changed));
    await compare(partial, edited);
    assert.deepEqual((await targetRows())[0].slice(-3), ['12','0','1']);
    const changes = await rows('coverage-changes');
    assert.ok(changes.some(row => row[4] === 'Changed' && +row[5] === 11 && row[6] === '0'));
    assert.ok(changes.some(row => row[4] === 'Regained' && row[5] === '—' && row[6] === '0'));
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    await compare(full, full);
    await wait(page, '#coverage-changes', 'No product hours');
    const renamed = late('renamed.json');
    writeFileSync(renamed, readFileSync(full, 'utf8').replaceAll('DEMO-PRODUCT', 'OTHER-PRODUCT'));
    await compare(full, renamed, 'Cannot compare');
    await compare(full, usagePath, 'Cannot compare');
    await compare(full, reportPath, 'Cannot compare');
    await compare(full, sizedFile('too-big.json', 32 * 1024 * 1024), '32 MiB');
    assert.equal(await page.locator('#source-name').innerText(), 'full.zip');
    assert.equal(await page.locator('#hour').inputValue(), hour);
    await page.locator('#clear-saved').click();
    assert.equal(await page.locator('#coverage-after').inputValue(), '');
    assert.equal(await page.locator('#coverage-status').innerText(), '');
    console.log('Two-month product coverage, reverse losses, changed values, zeros and scope checks passed.');
    await navigate('analyze');
    const append = async files => {
      const [picker] = await Promise.all([page.waitForEvent('filechooser'), page.locator('#add-captures').press('Enter')]);
      await picker.setFiles(files);
    };
    const names = () => page.locator('#file-list bdi').allTextContents();
    const removeFile = index => page.getByRole('button', {name: 'Remove file ' + index + ' ·'}).press('Enter');
    await scan(file(first), '48 records');
    await append([file(second), file(first, 'last.rdw')]);
    assert.deepEqual(await names(), ['test.rdw', 'test.rdw', 'last.rdw']);
    assert.deepEqual(await rows(), []);
    assert.deepEqual(await writers(), []);
    await count.click();
    await wait(page, '#scan-status', '108 records');
    assert.deepEqual((await rows('source-counts')).slice(0, 2), [
      ['1', 'test.rdw', '70', '1', '48', '27,456'],
      ['2', 'test.rdw', '89', '1', '12', '2,848']
    ]);
    await removeFile(1);
    assert.deepEqual(await rows('source-counts'), []);
    assert.deepEqual(await names(), ['test.rdw', 'last.rdw']);
    await count.click();
    await wait(page, '#scan-status', '60 records');
    assert.deepEqual(await rows(), [['70', '1', '48'], ['89', '1', '12']]);
    await removeFile(2);
    assert.equal(await page.locator('#scan-results').isHidden(), true);
    await removeFile(1);
    assert.equal(await count.isDisabled(), true);
    assert.equal(await page.locator('#add-captures').evaluate(el => document.activeElement === el), true);

    const early = 'without-boundary-day.rdw', extra = 'late-boundary-day.rdw';
    await captures.setInputFiles(late(early));
    await page.locator('[name=model]').setInputFiles(late('contributors-model.json'));
    await mapping.setInputFiles(late('contributors-map.csv'));
    await page.locator('[name=activity]').setInputFiles(late('contributors-activity.csv'));
    await page.locator('#framing').selectOption('rdw');
    const analyzeLate = async label => {
      await runButton.click();
      await wait(page, '#source-name', label);
      assert.equal(await warning.isVisible(), false);
      await navigate('reports');
      const [download] = await Promise.all([page.waitForEvent('download'), page.locator('#usage-download').click()]);
      await navigate('analyze');
      return download.path();
    };
    const beforeAdd = await analyzeLate(early);
    await append(late(extra));
    assert.deepEqual(await names(), [early, extra]);
    assert.equal(await warning.isVisible(), true);
    assert.equal(await page.locator('#framing').inputValue(), 'rdw');
    const afterAdd = await analyzeLate(early + ' + ' + extra);
    const retained = await zip.getAttribute('href');
    await append(file(second.subarray(0, -1), 'bad.rdw'));
    await runButton.click();
    await page.waitForSelector('#announcement.error');
    assert.equal(await warning.isVisible(), true);
    await removeFile(3);
    assert.equal(await warning.isVisible(), false);
    assert.equal(await page.locator('#announcement').textContent(), '');
    assert.equal(await page.locator('#run-progress').textContent(), '');
    await removeFile(2);
    assert.deepEqual(await names(), [early]);
    assert.match(await warning.innerText(), /last successful analysis .*late-boundary-day.rdw/);
    await page.locator('#restore-inputs').click();
    assert.deepEqual(await names(), [early, extra]);
    assert.equal(await warning.isVisible(), false);
    assert.equal(await zip.getAttribute('href'), retained);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    await navigate('overview');
    if (!await page.locator('#coverage-before').isVisible()) await page.locator('#coverage-panel summary').click();
    await compare(beforeAdd, afterAdd);
    assert.deepEqual(await targetRows(), [
      ['2024-01', 'CPC-A', 'DEMO-PRODUCT', '732', '744', '12', '0', '0'],
      ['2024-02', 'CPC-A', 'DEMO-PRODUCT', '684', '696', '12', '0', '0']
    ]);
    console.log('Keyboard capture edits, same names, scan invalidation, late input coverage and restore passed.');
    assert.deepEqual(errors, []);
    console.log('Hosted capture size checks passed.');
  } finally {
    if (browser) await browser.close();
    if (server) server.kill();
    rmSync(root, {recursive: true, force: true});
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
