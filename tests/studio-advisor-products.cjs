/* Two-product limits and illustrative estimates in hosted Studio. */
const assert = require('node:assert/strict');
const {execFileSync, spawn} = require('node:child_process');
const {mkdtempSync, rmSync} = require('node:fs');
const {tmpdir} = require('node:os');
const {join, resolve} = require('node:path');
const {chromium} = require('playwright');

const project = resolve(__dirname, '..');
const python = process.env.COST_ANALYZER_TEST_PYTHON || 'python3';
const root = mkdtempSync(join(tmpdir(), 'studio-advisor-'));
const run = (...args) => execFileSync(python, args, {cwd: project});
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
    const page = await browser.newPage({viewport: {width: 1360, height: 940}});
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    const at = selector => page.locator(selector);
    await page.goto(`http://127.0.0.1:${port}/`);
    const studio = selector => at('#studio-ui').locator(selector);
    const optimize = () => studio('#rail [data-act="nav:scenarios"]').click();
    await optimize();
    await studio('#scope').selectOption({label:'z/OS'});
    const target = studio('#advisor-target'), product = studio('#impact-product');
    const rate = studio('#impact-rate'), amount = studio('#impact-amount'), limit = studio('#impact-limit');
    const body = studio('#impact-body'), detail = studio('#impact-detail');
    await target.fill('1191');
    await studio('#advisor-products summary').click();
    await product.selectOption({label:'CICS TS'});
    assert.equal(await product.locator('option').filter({hasText:/^z\/OS$/}).count(), 0);
    assert.match(await detail.innerText(), /CICS TS · PROD01 at 20% · 682 → 588.8 MSU/);
    assert.match(await detail.innerText(), /Jan 15 · 14:00 · LPAR contribution 466 → 372.8 MSU/);
    for (const bad of ['-1', '1e2', '0', '3.1234567']) {
      await rate.fill(bad);
      assert.match(await amount.innerText(), /positive rate/);
    }
    await rate.fill('3.125');
    await studio('#impact-currency').selectOption('EUR');
    assert.match(await amount.innerText(), /93.2 MSU × 3.125 EUR\/MSU ≈ 291.25 EUR/);
    assert.equal(await studio('#opt-rate').inputValue(), '');
    const pending = page.waitForEvent('download');
    await studio('#opt-save').click();
    const usage = require('node:fs').readFileSync(await (await pending).path(), 'utf8');
    assert.doesNotMatch(usage, /EUR|rate|estimate|291\.25/i);
    await rate.fill('0.0125');
    assert.match(await amount.innerText(), /1.17 EUR/);
    await target.fill('1284');
    assert.match(await body.innerText(), /already met.*CICS TS.*primary product/);
    assert.equal(await rate.count(), 0);
    await target.fill('1275');
    assert.equal(await rate.inputValue(), '');
    const rows = studio('#impact-results tbody tr');
    assert.deepEqual(await rows.locator('td:first-child').allTextContents(),
      ['DB2A', 'PROD01', 'PROD02', 'BATCH', 'SYS01']);
    await studio('[aria-label="Inspect PROD02"]').click();
    assert.match(await detail.innerText(), /No positive contribution/);
    await page.setViewportSize({width:390,height:844});
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await limit.fill('1e4');
    assert.equal(await rows.count(), 0);
    assert.match(await body.innerText(), /nonnegative/);
    await rate.fill('3');
    await limit.fill('588.799999999999999999');
    assert.match(await body.innerText(), /No single LPAR/);
    assert.equal(await amount.count(), 0);
    await limit.fill('588.8');
    assert.equal(await rows.count(), 1);
    assert.deepEqual((await rows.locator('td').allTextContents()).slice(0,5),
      ['PROD01','20%','1191','588.8','93.2']);
    await studio('#advisor-max').fill('19');
    assert.equal(await rows.count(), 0);
    await studio('#advisor-max').fill('20');
    assert.equal(await limit.inputValue(), '588.8');
    await studio('[aria-label="Model PROD01 at 20%"]').click();
    assert.equal(await studio('#reduce').inputValue(), '20');
    assert.equal(await studio('#scenarioPart option:checked').textContent(), 'PROD01');
    await limit.fill('');
    assert.equal(await rows.count(), 5);
    await product.selectOption({label:'Db2 for z/OS'});
    assert.equal(await rate.inputValue(), '');
    await page.setViewportSize({width:1360,height:940});

    // A 10% cut adds a tied hour. A 20% cut moves the peak to the hour with B alone.
    const cpc = 'CPC', members = ['A', 'B'], mismatch = '30.000000001';
    const hours = Array.from({length:744}, (_, i) => {
      const hour = new Date(Date.UTC(2025, 0, 1, i)).toISOString().slice(0,19);
      const total = i === 0 ? '30' : i < 3 ? '9' : '0';
      const lpar_means = i === 0 ? {A:'10', B:'20'} : i === 1 ? {A:'9',B:'0'} : {A:'0', B:total};
      return {cpc, hour, complete:true, lpar_means,
        active_product_lpars:{Shift:i < 2 ? ['A'] : ['B'], Partial:members, Excluded:members, Mismatch:members},
        product_means:i ? {Shift:total, Partial:total, Excluded:total, Mismatch:total} :
          {Shift:'10', Partial:'10', Mismatch:mismatch},
        product_exclusions:i ? {} : {
          Partial:{status:'partial', eligible_lpars:['A'], withheld_active_lpars:['B'], raw_product_msu:total},
          Excluded:{status:'excluded', eligible_lpars:[], withheld_active_lpars:members, raw_product_msu:total},
        }};
    });
    const monthly = [{usage:'2025-01', usage_period:'calendar', period_start:hours[0].hour,
      period_end_exclusive:'2025-02-01T00:00:00', expected_hours:744,
      rows:[[null,'30'], ['Shift','10'], ['Partial','10'], ['Excluded','9'], ['Mismatch',mismatch]]
        .map(([product,peak]) => ({cpc, product, outside_model:0,
          observed:product === 'Excluded' ? 743 : 744, excluded:product === 'Excluded' ? 1 : 0,
          levels:[[peak, product === 'Excluded' ? [hours[1].hour,hours[2].hour] : [hours[0].hour]]]}))}];
    await studio('[data-act="import"]').first().click();
    await studio('#file').setInputFiles({name:'exclusions.json', mimeType:'application/json',
      buffer:Buffer.from(JSON.stringify({format:'workbench-usage-v1', missing:[], hours, monthly}))});
    await studio('main').filter({hasText:'exclusions.json'}).waitFor();
    await optimize();
    await target.fill('28');
    await studio('#advisor-products summary').click();
    await product.selectOption({label:'Shift'});
    assert.match(await detail.innerText(), /peak shifts.*0 peak hours in common/);
    await target.fill('29');
    assert.match(await detail.innerText(), /2 peak hours · first at Jan 1 · 00:00/);
    await studio('[aria-label="Inspect B"]').click();
    assert.match(await detail.innerText(), /peak stays unchanged/);
    for (const [label, reason] of [['Partial', /exclusions · 1/],
      ['Excluded', /743 of 744/], ['Mismatch', /1 unverified/]]) {
      await product.selectOption({label});
      assert.match(await body.innerText(), reason);
      assert.equal(await rate.count(), 0);
      assert.equal(await rows.count(), 0);
    }
    // Repeated ordered sums can share a peak calculation, but each of the
    // 744 hours must be counted when explaining ties. Count work, not time.
    const wide = await page.evaluate(() => {
      const D = WorkbenchView, names = Array.from({length:48}, (_, i) => 'L'+i);
      const lpar_means = Object.fromEntries(names.map(id => [id, '1.333333333333333333333333333']));
      const total = D.decimal(D.rosterSum(new Map(names.map(id => [id, D.scaledMsu(lpar_means[id])]))));
      const hour = i => new Date(Date.UTC(2025, 0, 1, i)).toISOString().slice(0,19);
      const month = {usage:'2025-01', period_start:hour(0), period_end_exclusive:hour(744), expected_hours:744};
      const model = {hours:Array.from({length:744}, (_, i) => ({cpc:'C', hour:hour(i), complete:true,
        lpar_means, active_product_lpars:{Other:names}, product_means:{Other:total}}))};
      const primary = StudioOptimization.measurements(model, month, 'C', null);
      const root = document.createElement('div');
      StudioAdvisorProducts.render(root, {model, month, cpc:'C', product:null, s:{products:['Other']},
        ...primary, ...StudioAdvisor.evaluate(primary, month, '63.9', '20'), esc:String, time:String,
        sel:id => `<select id="${id}"><option value=""></option><option value="0">Other</option></select>`});
      const picker = root.querySelector('#impact-product');
      picker.value = '0';
      const sum = D.rosterSum;
      let calls = 0;
      D.rosterSum = (...args) => { calls++; return sum(...args); };
      try {
        picker.onchange();
        const first = calls;
        calls = 0;
        const limit = root.querySelector('#impact-limit');
        limit.value = '63.8';
        limit.oninput();
        return {first, joint:calls, count:root.querySelectorAll('tbody tr').length,
          detail:root.querySelector('#impact-detail').textContent};
      } finally {
        D.rosterSum = sum;
      }
    });
    assert.equal(wide.count, 48);
    assert.match(wide.detail, /at 15%.*744 peak hours in common/s);
    assert.ok(wide.first < 3000 && wide.joint < 3000, JSON.stringify(wide));
    assert.deepEqual(errors, []);
    console.log('Studio two-product advisor, joint limits, peak ties, usage export and exclusions passed.');
  } finally {
    await browser?.close();
    server?.kill();
    rmSync(root, {recursive:true, force:true});
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
