/* Browser acceptance through the hosted build's standard Overview and upload form. */
const assert = require('node:assert/strict');
const {execFileSync, spawn} = require('node:child_process');
const {mkdtempSync, rmSync, readFileSync, copyFileSync} = require('node:fs');
const {tmpdir} = require('node:os');
const {join, resolve} = require('node:path');
const {chromium} = require('playwright');

const project = resolve(__dirname, '..');
const python = process.env.COST_ANALYZER_TEST_PYTHON || 'python3';
const root = mkdtempSync(join(tmpdir(), 'site-monthly-pair-'));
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
    const page = await browser.newPage({viewport: {width: 360, height: 844}});
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    const at = selector => page.locator(selector);
    const file = name => join(root, name);
    const view = page.frameLocator('#pair-frame');
    const first = '2024-02-01T22:00:00', second = '2024-02-02T00:00:00';
    const later = '2024-02-01T23:00:00', last = '2024-03-01T23:00:00';
    const choose = label => at('#scope').selectOption({label});
    const product = 'DEMO-PRODUCT';
    const wlm = at('#pair-wlm'), jobs = at('#pair-jobs');
    async function checkSelection(name, reference, compared) {
      const [download] = await Promise.all([page.waitForEvent('download'),
        view.locator(`a[download="${name}"]:not(#wlm-revised)`).click()]);
      const input = JSON.parse(readFileSync(await download.path(), 'utf8'));
      assert.deepEqual(input, {
        schema: name.includes('wlm') ? 'workbench-monthly-wlm-contributors-v1' : 'workbench-monthly-job-peak-comparison-v1',
        cpc:'CPC-A', product, reference_usage_month:'2024-01', compared_usage_month:'2024-02',
        reference_peak_hour: reference, compared_peak_hour: compared
      });
    }
    async function analyze(script, capture, includeJobs) {
      const folder = file(script);
      run('examples/' + script + '.py', folder);
      await at('[data-view="analyze"]').click();
      await at('#smf-files').setInputFiles(join(folder, capture));
      for (const [name, suffix] of Object.entries({model:'model.json', mapping:'map.csv', activity:'activity.csv'})) {
        await at(`input[name=${name}]`).setInputFiles(join(folder, 'contributors-' + suffix));
      }
      if (includeJobs) {
        await at('#pricing-details').evaluate(el => { el.open = true; });
        await at('[name=job_windows]').check();
      }
      await at('#run-analysis').click();
      await wait(page, '#source-name', capture);
      await choose(product);
      await at('#peak-hour').selectOption(first);
      assert.equal(await at('#pair-month').inputValue(), '2024-02');
      assert.equal(await at('#pair-hour').inputValue(), second);
    }
    const tiedRows = () => at('#tied-table tbody tr').evaluateAll(rows =>
      rows.map(row => Array.from(row.cells, cell => cell.textContent)));
    async function compareTies() {
      await at('#peak-hour').selectOption(first);
      assert.deepEqual(await at('#tied-hour option').evaluateAll(items => items.map(item => item.value)), ['', later]);
      await at('#tied-hour').selectOption(later);
      assert.deepEqual(await tiedRows(), [
        ['ALPHA', 'Shared', '70.5', '60', '-10.5'],
        ['BETA', 'Shared', '29.5', '40', '10.5'],
        ['SPARE', 'Shared', '0', '0', '0']
      ]);
      await at('#peak-hour').selectOption(later);
      assert.deepEqual(await tiedRows(), []);
      await at('#tied-hour').selectOption(first);
      assert.deepEqual((await tiedRows())[0], ['ALPHA', 'Shared', '60', '70.5', '10.5']);
    }
    await page.goto(`http://127.0.0.1:${port}/#overview`);
    await wait(page, '#product-breakdown', 'DEMO-REGISTERED');
    assert.ok(await at('#peak-pair').isHidden());
    await analyze('make_monthly_wlm_contributors_demo', 'monthly-wlm-capture.rdw', false);
    assert.ok(await jobs.isDisabled());
    assert.match(await at('#pair-note').innerText(), /Include Job\/STC/);
    // Pending edits in Analyze files cannot change the capture behind this result.
    await at('[data-view=analyze]').click();
    await at('[name=mapping]').setInputFiles([]);
    await at('[data-view=overview]').click();
    await wlm.press('Enter');
    const batch = view.locator('#wlm-grid tbody tr').filter({hasText:'BATCH'});
    await batch.waitFor({timeout:90000});
    assert.deepEqual((await batch.locator('td').allTextContents()).filter((_,i) => [2,7,10].includes(i)), ['120','48','-72']);
    assert.ok(await at('#pair-suites').isHidden());
    await checkSelection('monthly-wlm-selection.json', first, second);
    await at('#pair-back').press('Enter');
    assert.equal(await at('#peak-hour').inputValue(), first);
    assert.equal(await at('#pair-hour').inputValue(), second);
    assert.ok(await at('#pair-title').evaluate(el => document.activeElement === el));
    await analyze('make_monthly_job_peak_demo', 'contributors-capture.rdw', true);
    assert.ok(await jobs.isDisabled());
    assert.match(await at('#pair-note').innerText(), /windows overlap/);
    await at('#peak-hour').selectOption(later);
    assert.ok(await jobs.isDisabled());
    await at('#pair-hour').selectOption(last);
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await jobs.click();
    const rows = view.getByRole('table',{name:/Observed window totals/}).locator('tbody tr');
    await rows.first().waitFor({timeout:90000});
    const values = i => rows.nth(i).locator('td').allTextContents();
    assert.deepEqual((await values(0)).filter((_,i) => [0,3,6,9].includes(i)), ['ALPHA','164','78','-86']);
    assert.deepEqual((await values(1)).slice(0,10), ['BETA','0','0','0','27','6','—','—','—','—']);
    assert.match((await values(1)).at(-1), /Incomplete or incompatible SMF 30 evidence/);
    assert.equal((await values(2))[9], '0');
    await checkSelection('monthly-job-peak-selection.json', later, last);
    const suite = page.frameLocator('#suite-frame');
    assert.ok(await at('#suite-run').isDisabled());
    assert.equal(await at('#suite-scope').innerText(), 'CPC-A · ALPHA, BETA, SPARE');
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    const definitions = join(project, 'examples/monthly-suite-definitions.json');
    const duplicate = readFileSync(definitions, 'utf8').replace('"sid":', '"sid":"ignored","sid":');
    await at('#suite-file').setInputFiles({name:'duplicate.json', mimeType:'application/json', buffer:Buffer.from(duplicate)});
    await at('#suite-run').click();
    await wait(page, '#suite-status', 'duplicate JSON key');
    assert.ok(await at('#suite-result').isHidden());
    await at('#suite-file').setInputFiles(definitions);
    await at('#suite-run').click();
    const totals = suite.getByRole('table', {name:'Suite totals', exact:true}).locator('tbody tr');
    await totals.first().waitFor({timeout:90000});
    const suiteRow = async i => (await totals.nth(i).locator('td').allTextContents()).slice(0,5);
    assert.deepEqual(await suiteRow(0), ['Daily batch','Observed','76','16','92']);
    assert.deepEqual(await suiteRow(1), ['Spare monitor','Observed','0','0','0']);
    assert.deepEqual(await suiteRow(2), ['Expected but not observed','Unavailable','—','—','—']);
    await suite.locator("#suite-3 summary").click();
    assert.match(await suite.locator("#suite-3").innerText(), /Unobserved run/);
    const balance = suite.getByRole('table', {name:'Captured SMF 30 balance by LPAR'}).locator('tbody tr').filter({hasText:'ALPHA'});
    assert.deepEqual((await balance.locator('td:nth-child(5)').allTextContents()).slice(0,3), ['164','92','72']);
    const [replay] = await Promise.all([page.waitForEvent('download'),
      suite.locator('a[download="job-stc-suites-selection.json"]').click()]);
    assert.deepEqual(JSON.parse(readFileSync(await replay.path(), 'utf8')),
      JSON.parse(readFileSync(join(project,'examples/job-stc-suites-selection.json'),'utf8')));
    await at('#suite-back').press('Enter');
    assert.ok(await rows.first().isVisible());
    await at('#suite-window').selectOption('compared');
    await at('#suite-run').click();
    await totals.first().waitFor({timeout:90000});
    assert.match(await suite.locator('body').innerText(), /2024-03-01T23:00:00/);
    assert.equal((await suiteRow(0))[1], 'Unavailable');
    await at('#pair-hour').selectOption(second);
    assert.equal(await at('#suite-frame').getAttribute('srcdoc'), null);
    assert.equal(await at('#suite-file').inputValue(), '');
    assert.equal(await at('#pair-frame').getAttribute('srcdoc'), null);
    assert.ok(await jobs.isDisabled());
    const maximum = name => at('#sensitivity-limits input[name="' + name + '"]');
    const windowed = at('#sensitivity-window');
    const fromHour = at('#sensitivity-first'), throughHour = at('#sensitivity-last');
    const solve = at('#sensitivity-solve');
    const selectLimit = name => at('#sensitivity-selection input[name="' + name + '"]');
    const goal = at('#sensitivity-target');
    const adjusted = at('#sensitivity-status');
    const topRows = (count = 2) => at('#sensitivity-results tbody tr').evaluateAll((rows, n) =>
      rows.slice(0, n).map(row => Array.from(row.cells, cell => cell.textContent)), count);
    const startScenario = async value => {
      await at('#sensitivity-panel summary').click();
      assert.equal(await at('#sensitivity-target').inputValue(), '');
      assert.equal(await windowed.isChecked(), false);
      await at('#sensitivity-target').fill(value);
    };
    const singleRows = () => at('#single-results tbody tr').evaluateAll(rows =>
      rows.map(row => Array.from(row.cells, cell => cell.textContent)));
    const target = at('#single-target'), status = at('#single-status');
    const openTarget = async value => {
      await at('#single-panel summary').click();
      assert.equal(await target.inputValue(), '');
      await target.fill(value);
    };
    await openTarget('40');
    assert.deepEqual(await singleRows(), [
      ['ALPHA', 'Not ruled out', '—', '—'],
      ['BETA', 'Ruled out', '2024-02-01 22:00', '70.5'],
      ['SPARE', 'Ruled out', '2024-02-01 22:00', '100']
    ]);
    await startScenario('100');
    await maximum('ALPHA').fill('65.25');
    assert.deepEqual(await topRows(), [
      ['2024-02-01 23:00', '100', '100', '0'],
      ['2024-02-01 22:00', '100', '94.75', '5.25']
    ]);
    await compareTies();
    await at('#month').selectOption('2024-02');
    assert.deepEqual(await topRows(), []);
    assert.deepEqual(await tiedRows(), []);
    assert.equal(await at('#pair-month').inputValue(), '2024-01');
    assert.equal(await at('#pair-hour').inputValue(), first);
    assert.ok(await jobs.isDisabled());
    await at('#month').selectOption('2024-01');
    await at('#lpar').selectOption('ALPHA');
    assert.ok(await at('#tied-lpars').isHidden());
    assert.ok(await at('#peak-pair').isHidden());
    await at('#lpar').selectOption('');
    await at('#hour').selectOption('2024-02-01T20:00:00');
    assert.ok(await at('#tied-lpars').isHidden());
    assert.ok(await at('#peak-pair').isHidden());
    await at('[data-view="reports"]').click();
    for (const [selector, name] of [['#zip-download', 'full.zip'], ['#usage-download', 'usage.json']]) {
      const [download] = await Promise.all([page.waitForEvent('download'), at(selector).click()]);
      await download.saveAs(file(name));
    }
    assert.doesNotMatch(readFileSync(file('usage.json'), 'utf8'), /BATCH|gp_seconds|SAMENAME|JOB00001|monthly-job-peak|Daily batch|batch-56|job-stc-suites/);
    await at('[data-view=overview]').click();
    const compare = at('#sensitivity-months');
    const months = at('#sensitivity-comparison > div > .tablescroll > table > tbody > tr');
    const monthRows = () => months.evaluateAll(rows => rows.map(row =>
      Array.from(row.cells, cell => cell.textContent).slice(0, 6)));
    async function compareMonths(gap) {
      await startScenario('110');
      assert.ok(!await compare.isChecked());
      await compare.check();
      assert.deepEqual(await monthRows(), []);
      await maximum('ALPHA').fill('50');
      assert.deepEqual(await monthRows(), [
        ['2024-01', '744 / 744', '100', '90', '2024-02-01 23:00', 'Target met'],
        gap ? ['2024-02', '695 / 696', '120', '110', '2024-03-01 23:00', 'Incomplete'] :
          ['2024-02', '696 / 696', '120', '120', '2024-02-02 00:00', 'Above target']
      ]);
      await months.nth(1).locator('summary').click();
      const ties = await months.nth(1).locator('tbody tr').evaluateAll(rows =>
        rows.map(row => Array.from(row.cells, cell => cell.textContent)));
      assert.deepEqual(ties, [...(gap ? [] : [['2024-02-02 00:00','120','120']]), ['2024-03-01 23:00','120','110']]);
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      await maximum('ALPHA').fill('bad');
      assert.deepEqual(await monthRows(), []);
      await maximum('ALPHA').fill('50');
      await windowed.check();
      assert.ok(await compare.isDisabled());
      assert.deepEqual(await monthRows(), []);
      await windowed.uncheck();
      await compare.check();
      await solve.check();
      assert.deepEqual(await monthRows(), []);
    }
    for (const name of ['full.zip', 'usage.json']) {
      await at('#saved-report').setInputFiles(file(name));
      await wait(page, '#source-name', name);
      await choose(product);
      await compareTies();
      await compareMonths(false);
      assert.ok(await at('#peak-pair').isHidden());
      assert.ok(await at('#pair-suites').isHidden());
      assert.equal(await at('#pair-frame').getAttribute('srcdoc'), null);
    }
    for (const gap of [false, true]) {
      run('examples/make_monthly_peak_contributors_demo.py', root, ...(gap ? ['--variant', 'gap'] : []));
      const path = gap ? 'partial-months.zip' : 'months.zip';
      run('cost_analyzer.py', file('contributors-capture.rdw'), '--model', file('contributors-model.json'),
        '--map', file('contributors-map.csv'), '--activity', file('contributors-activity.csv'), '--out', file(path));
      await at('#saved-report').setInputFiles(file(path));
      await wait(page, '#source-name', path);
      await choose(product);
      await compareMonths(gap);
    }
    for (const gap of [false, true]) {
      run('examples/make_base_tier_pricing_demo.py', root, ...(gap ? ['--gap'] : []));
      const name = gap ? 'gap.zip' : 'tier.zip';
      run('cost_analyzer.py', file('base-tier-monthly.rdw'), '--model', file('base-tier-monthly-model.json'),
        '--map', 'examples/synthetic70-map.csv', '--activity', file('base-tier-activity.csv'), '--out', file(name));
      await at('#saved-report').setInputFiles(file(name));
      await wait(page, '#source-name', name);
      await choose('AT-TIER');
      await openTarget('10');
      assert.match(await status.innerText(), /Target already met/);
      await at('#month').selectOption('2024-02');
      assert.match(await status.innerText(), gap ? /695 of 696 hours. 1 above target.*Incomplete evidence/ : /696 of 696 hours. 1 above target/);
      assert.match(await status.innerText(), /Largest observed excess: 1 MSU/);
      assert.deepEqual(await singleRows(), [
        ['DEMOA1', gap ? 'Unknown' : 'Not ruled out', '—', '—'],
        ['DEMOA2', 'Ruled out', '2024-03-01 23:00', '11']
      ]);
      await startScenario('10');
      await maximum('DEMOA1').fill('10');
      assert.match(await adjusted.innerText(), gap ? /695 of 696 hours.*cannot be confirmed/ : /696 of 696 hours.*Target met/);
      assert.match(await adjusted.innerText(), /Observed peak 11 MSU. Adjusted peak 10 MSU/);
      await solve.check();
      assert.deepEqual(await topRows(), []);
      await selectLimit('DEMOA1').check();
      assert.match(await adjusted.innerText(), gap ? /695 of 696 hours.*cannot be confirmed/ : /Highest common limit: 10 MSU/);
      if (gap) {
        assert.deepEqual(await topRows(), []);
        await windowed.check();
        await fromHour.selectOption('2024-03-01T23:00:00');
        assert.match(await adjusted.innerText(), /695 of 696 hours.*cannot be confirmed/);
        await windowed.uncheck();
      }
      await solve.uncheck();
      await maximum('DEMOA1').fill('-1');
      assert.match(await adjusted.innerText(), /nonnegative/);
      assert.deepEqual(await topRows(), []);
      await maximum('DEMOA1').fill('0');
      await at('#lpar').selectOption('DEMOA1');
      assert.deepEqual(await topRows(), []);
      assert.ok(await at('#sensitivity-controls').isHidden());
      assert.ok(await target.isDisabled());
      assert.deepEqual(await singleRows(), []);
      await at('#lpar').selectOption('');
      await choose('Whole CPC');
      assert.deepEqual(await singleRows(), [
        ['DEMOA1', gap ? 'Unknown' : 'Not ruled out', '—', '—'],
        ['DEMOA2', 'Ruled out', '2024-03-01 23:00', '11']
      ]);
      await target.fill('10.5');
      assert.match(await status.innerText(), /whole number/);
      assert.deepEqual(await singleRows(), []);
    }
    // Replay the engine's 28-digit arithmetic on repeating 20-minute means.
    run('-m', 'tests.make_single_lpar_thirds', root);
    run('cost_analyzer.py', file('capture.rdw'), '--model', file('model.json'),
      '--map', file('sid.csv'), '--out', file('thirds.zip'));
    await at('#saved-report').setInputFiles(file('thirds.zip'));
    await wait(page, '#source-name', 'thirds.zip');
    await choose('Whole CPC');
    await openTarget('2');
    assert.match(await status.innerText(), /744 of 744 hours. 1 above target. Largest observed excess: 1 MSU/);
    assert.deepEqual(await singleRows(), [
      ...['LP01','LP02','LP03'].map(lp => [lp, 'Ruled out', '2025-01-01 00:00', '2.333333333333333333333333333']),
      ['LP04', 'Not ruled out', '—', '—']
    ]);
    await choose('BENCH REGISTERED');
    await target.fill('1');
    assert.match(await status.innerText(), /744 of 744 hours. 2 above target/);
    assert.deepEqual((await singleRows())[3], ['LP04', 'Ruled out', '2025-01-01 01:00', '1.333333333333333333333333333']);
    await startScenario('1.333333333333333333333333333');
    await maximum('LP04').fill('0');
    assert.match(await adjusted.innerText(), /744 of 744 hours.*Adjusted peak 1.333333333333333333333333333 MSU.*Target met/);
    await solve.check();
    await selectLimit('LP04').check();
    assert.match(await adjusted.innerText(), /Highest common limit: 0 MSU.*Adjusted peak 1.333333333333333333333333333 MSU/);
    // JavaScript would reorder the first three keys from 1,3,2 to 1,2,3.
    for (const ordered of [false, true]) {
      const name = ordered ? 'ordered.zip' : 'numeric.zip';
      run('-m', 'tests.make_single_lpar_thirds', root, '--numeric', ...(ordered ? ['--order'] : []));
      run('cost_analyzer.py', file('capture.rdw'), '--model', file('model.json'),
        '--map', file('sid.csv'), '--out', file(name));
      await at('#saved-report').setInputFiles(file(name));
      await wait(page, '#source-name', name);
      await choose('Whole CPC');
      await openTarget('3');
      if (ordered) {
        assert.match(await status.innerText(), /744 of 744 hours. 1 above target/);
        assert.deepEqual((await singleRows())[3], ['4', 'Not ruled out', '—', '—']);
      } else {
        assert.match(await status.innerText(), /743 of 744 hours.*Incomplete evidence.*numeric LPAR order/);
        assert.deepEqual(await singleRows(), []);
      }
      await choose('BENCH REGISTERED');
      await target.fill('1');
      assert.match(await status.innerText(), /744 of 744 hours. 1 above target/);
      assert.deepEqual((await singleRows())[3], ['4', 'Not ruled out', '—', '—']);
    }
    if (process.env.COST_ANALYZER_MONTH_ZIP) {
      copyFileSync(process.env.COST_ANALYZER_MONTH_ZIP, file('bench.zip'));
      for (const name of ['bench.zip', 'bench.json']) {
        await at('#saved-report').setInputFiles(file(name));
        await wait(page, '#source-name', name);
        assert.ok(await at('#tied-lpars').isHidden());
        await choose('BENCH REGISTERED');
        await openTarget('12886');
        assert.match(await status.innerText(), /744 of 744 hours. 2 above target/);
        assert.deepEqual(await singleRows(), Array.from({length:34}, (_, i) => [
          'LP' + String(i + 1).padStart(2, '0'), 'Ruled out', '2025-01-31 ' + (i % 2 ? '23' : '22') + ':00', '12920'
        ]));
        await startScenario('12886');
        await maximum('LP02').fill('710');
        assert.match(await adjusted.innerText(), /744 of 744 hours.*Adjusted peak 12920 MSU across 1 hour.*1 hour.*above target/);
        const earlier = ['2025-01-31 22:00', '12920', '12886', '34'];
        assert.deepEqual(await topRows(3), [
          ['2025-01-31 23:00', '12920', '12920', '0'],
          ['2025-01-31 21:00', '12886', '12886', '0'],
          earlier
        ]);
        await maximum('LP01').fill('710');
        assert.match(await adjusted.innerText(), /Adjusted peak 12886 MSU across 2 hour.*Target met/);
        assert.deepEqual(await topRows(), [earlier, ['2025-01-31 23:00', '12920', '12886', '34']]);
        await solve.check();
        await selectLimit('LP02').check();
        assert.match(await adjusted.innerText(), /impossible even with a common limit of 0 MSU/);
        assert.deepEqual(await topRows(1), [['2025-01-31 23:00', '12920', '12920', '0']]);
        await selectLimit('LP01').check();
        assert.match(await adjusted.innerText(), /Highest common limit: 710 MSU. At 711 MSU the peak is 12887 MSU/);
        assert.deepEqual(await topRows(), [earlier, ['2025-01-31 23:00', '12920', '12886', '34']]);
        await goal.fill('12920');
        assert.match(await adjusted.innerText(), /Target already met without reductions.*Adjusted peak 12920 MSU/);
        await goal.fill('-1');
        assert.deepEqual(await topRows(), []);
        await goal.fill('12886');
        await windowed.check();
        await fromHour.selectOption('2025-01-31T22:00:00');
        assert.match(await adjusted.innerText(), /2025-01-31 22:00 through 2025-01-31 23:00 inclusive .*Highest common limit: 710 MSU/);
        await solve.uncheck();
        await maximum('LP01').fill('676');
        await maximum('LP02').fill('676');
        assert.match(await adjusted.innerText(), /744 of 744 hours.*Adjusted peak 12886 MSU across 2 hour.*Target met/);
        assert.deepEqual(await topRows(), ['20', '21'].map(hour => ['2025-01-31 ' + hour + ':00', '12886', '12886', '0']));
        for (const hour of ['22', '23']) {
          const stamp = '2025-01-31 ' + hour + ':00';
          assert.deepEqual(await at('#sensitivity-results tbody tr').filter({hasText:stamp}).locator('td').allTextContents(),
            [stamp, '12920', '12852', '68']);
        }
        await throughHour.selectOption('2025-01-31T22:00:00');
        assert.deepEqual(await topRows(1), [['2025-01-31 23:00', '12920', '12920', '0']]);
        await solve.check();
        assert.match(await adjusted.innerText(), /Target impossible.*Adjusted peak 12920 MSU/);
        await throughHour.selectOption('2025-01-31T21:00:00');
        assert.match(await adjusted.innerText(), /first hour at or before/);
        assert.deepEqual(await topRows(), []);
        await windowed.uncheck();
        assert.match(await adjusted.innerText(), /Highest common limit: 710 MSU/);
        await at('#peak-hour').selectOption('2025-01-31T22:00:00');
        await at('#tied-hour').selectOption('2025-01-31T23:00:00');
        assert.match(await at('#tied-reference').innerText(), /22:00 .*12,920 MSU/);
        assert.match(await at('#tied-summary').innerText(), /23:00 · 12,920 MSU · 17 left · 17 entered · 0 shared/);
        assert.deepEqual(await tiedRows(), Array.from({length:34}, (_, i) => {
          const n = i + 1, lpar = 'LP' + String(n).padStart(2, '0');
          return n % 2 ? [lpar, 'Entered', '—', String(743 + n), '—'] : [lpar, 'Left', String(742 + n), '—', '—'];
        }));
        assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
        if (name === 'bench.zip') {
          await at('[data-view=reports]').click();
          const [copy] = await Promise.all([page.waitForEvent('download'), at('#usage-download').click()]);
          await copy.saveAs(file('bench.json'));
          await at('[data-view=overview]').click();
        }
      }
    }
    assert.deepEqual(errors, []);
    console.log('Fresh monthly peak pairs, WLM changes, Job/STC overlap and incomplete timers, single-LPAR checks and usage-only reopening passed.');
  } finally {
    if (browser) await browser.close();
    if (server) server.kill();
    rmSync(root, {recursive: true, force: true});
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
