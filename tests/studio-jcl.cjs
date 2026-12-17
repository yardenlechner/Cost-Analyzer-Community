/* Generate both SMF filter jobs through the native Studio entry points. */
const assert = require('node:assert/strict');
const {spawn} = require('node:child_process');
const {mkdtempSync, rmSync, readFileSync} = require('node:fs');
const {tmpdir} = require('node:os');
const {join, resolve} = require('node:path');
const {chromium} = require('playwright');

const project = resolve(__dirname, '..');
const python = process.env.COST_ANALYZER_TEST_PYTHON || 'python3';
const root = mkdtempSync(join(tmpdir(), 'studio-jcl-'));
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
      page.on('pageerror', error => errors.push(error.stack));
      await page.goto(origin + '/');
      await page.getByLabel('Access code').fill(code);
      await page.getByRole('button', {name: 'Sign in'}).click();
      const studio = page.locator('#studio-ui');
      const tool = name => studio.locator('.tool-nav').getByRole('button', {name, exact: true}).click();
      const generate = async () => {
        if (viewport.width === 390) {
          await studio.getByRole('button', {name: 'More', exact: true}).click();
          if (new URL(page.url()).hash === '#advanced')
            assert.ok(await studio.locator('#rail [data-act="nav:history"]:focus').count());
        }
        await studio.locator('#rail [data-act="nav:data"]').click();
        await tool('Generate JCL');
        await page.locator('[data-panel=jcl]').waitFor();
        assert.equal(new URL(page.url()).hash, '#jcl');
      };
      const files = studio.locator('#history-files');
      const analyze = async capture => {
        await page.locator('[data-panel=jcl]').getByRole('button', {name: 'Load SMF files'}).click();
        if (capture) await files.setInputFiles(capture);
        if (!await studio.locator('#history-advanced').evaluate(el => el.open))
          await studio.locator('#history-advanced summary').click();
        await studio.locator('#history-once').click();
        await page.locator('[data-panel=analyze]').waitFor();
      };
      const source = page.locator('#jcl-source');
      const output = page.locator('#jcl-output');
      const profile = page.locator('#jcl-profile');
      const preview = page.locator('#jcl-preview');
      const download = page.locator('#jcl-download');
      const blocked = async () => {
        assert.ok(await download.isDisabled());
        assert.equal(await preview.textContent(), '');
        assert.ok((await page.locator('#jcl-status').innerText()).trim());
      };
      const empty = async () => {
        assert.equal(await source.inputValue(), '');
        assert.equal(await output.inputValue(), '');
        assert.equal(await profile.inputValue(), 'base');
        await blocked();
      };

      await generate();
      await empty();
      const guidance = await page.locator('[data-panel=jcl]').innerText();
      for (const pattern of [/FileZilla/i, /SITE RDW/i, /binary/i, /RETR/, /Count SMF records/, /WRITTEN/])
        assert.match(guidance, pattern);
      await page.waitForLoadState('networkidle');
      // Navigation can reload the logo and read the local History list.
      await page.context().route('**/*', route => {
        const request = route.request();
        if ([origin + '/mark.svg', origin + '/api/history'].includes(request.url()) && request.method() === 'GET' &&
            !request.postData() && !/SECRET0|YOUR.SMF|TEST.CA/i.test(JSON.stringify(request.headers())))
          return route.continue();
        errors.push(request.method() + ' ' + request.url());
        return route.abort();
      });

      const input = 'SECRET01.ABCDEFGH.@1234567.#AB-CD12.$ABCDEFG';
      const target = 'SECRET02.ABCDEFGH.@1234567.#AB-CD12.$ABCDEFG';
      assert.equal(input.length, 44);
      await source.fill(input.toLowerCase());
      await blocked();
      await output.fill(input);
      await blocked();
      assert.match(await page.locator('#jcl-status').innerText(), /different/i);
      await output.fill(target);
      assert.ok(await download.isEnabled());
      for (const field of [source, output]) {
        for (const bad of ['', 'NuLLFiLe', 'A..B', '.A', 'A.', 'A.1B', 'A.-B', 'ABCDEFGHI',
          'A_B', 'A B', "'A.B'", '&SYSUID..A', 'A(B)', 'A,DISP=OLD', 'A\n//X DD *',
          '<img src=x>', 'A.ß', 'AAAAAAAB.AAAAAAAB.AAAAAAAB.AAAAAAAB.AAAAAAA.B']) {
          await field.fill(bad);
          await blocked();
        }
        await field.fill('TEST.NULLFILE');
        assert.ok(await download.isEnabled());
        assert.match(await preview.textContent(), /DSN=TEST\.NULLFILE,/);
        await field.fill((field === source ? input : target).toLowerCase());
        assert.ok(await download.isEnabled());
      }

      async function checkJob(value, job, types, sourceName, outputName) {
        await source.fill(sourceName.toLowerCase());
        await output.fill(outputName.toLowerCase());
        await profile.selectOption(value);
        const subtypes = await page.locator('#jcl-subtypes').innerText();
        assert.match(subtypes, /70-1.*89-1/);
        if (value === 'full') assert.match(subtypes, /72-3.*30-2.*30-3/);
        else assert.doesNotMatch(subtypes, /72-3|30-2|30-3/);
        const name = job + '.jcl';
        const expected = readFileSync(join(project, 'docs', 'smf', name), 'utf8')
          .replace('YOUR.SMF.DAILY', () => sourceName)
          .replace(/&SYSUID\.\.CA\.(BASE|FULL)\.D001/, () => outputName);
        assert.ok(await preview.isVisible());
        const text = await preview.textContent();
        assert.equal(text, expected);
        assert.ok(text.includes(' OUTDD(SMFOUT,TYPE(' + types + '))'));
        for (const line of text.split('\n')) assert.ok(line.length <= 71, line);
        assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
        const [artifact] = await Promise.all([page.waitForEvent('download'), download.click()]);
        assert.equal(artifact.suggestedFilename(), name);
        assert.equal(readFileSync(await artifact.path(), 'utf8'), text);
      }

      await checkJob('base', 'CABASE', '70,89', 'YOUR.SMF.DAILY', 'TEST.CA.BASE.D001');
      await checkJob('full', 'CAFULL', '30,70,72,89', 'YOUR.SMF.DAILY', 'TEST.CA.FULL.D001');
      await checkJob('full', 'CAFULL', '30,70,72,89', input, target);
      const full = await preview.textContent();
      await analyze(join(project, 'examples', 'synthetic70.rdw'));
      await generate();
      assert.equal(await preview.textContent(), full);
      await page.locator('#jcl-reset').click();
      await empty();
      await source.fill(input);
      await output.fill(target);
      await profile.selectOption('full');
      assert.equal(await preview.textContent(), full);
      await analyze();
      assert.match(await page.locator('#file-list').innerText(), /synthetic70\.rdw/);
      await page.locator('#clear-session').click();
      await page.locator('#guided-choose').click();
      assert.equal(await files.evaluate(el => el.files.length), 0);
      await generate();
      await empty();
      await page.close();
      assert.deepEqual(errors, []);
    }
    console.log('Studio JCL passed desktop and mobile generation, validation, downloads and clearing.');
  } finally {
    await browser?.close();
    server?.kill();
    rmSync(root, {recursive: true, force: true});
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
