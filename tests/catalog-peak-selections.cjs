/* Saved catalog -> offline JSON downloads -> normal CLI reports. */
const assert = require('node:assert/strict');
const {execFileSync} = require('node:child_process');
const {mkdtempSync, readFileSync, rmSync} = require('node:fs');
const {tmpdir} = require('node:os');
const {join, resolve} = require('node:path');
const {chromium} = require('playwright');

const work = mkdtempSync(join(tmpdir(), 'catalog-peaks-'));
const python = (...args) => execFileSync(process.env.COST_ANALYZER_TEST_PYTHON || 'python3',
  ['-B', ...args], {cwd:resolve(__dirname, '..'), encoding:'utf8'});
const jan = '2024-01', feb = '2024-02';
const early = '2024-02-01T22:00:00', late = '2024-02-01T23:00:00';
const first = '2024-02-02T00:00:00', last = '2024-03-01T23:00:00';

(async () => {
  let browser;
  try {
    browser = await chromium.launch({executablePath:process.env.COST_ANALYZER_TEST_BROWSER, headless:true});
    const page = await browser.newPage({offline:true, timezoneId:'America/New_York'});
    const errors = [];
    page.on('pageerror', error => errors.push(String(error)));
    const wlm = page.getByRole('button', {name:'Download WLM selection'});
    const jobs = page.getByRole('button', {name:'Download Job/STC selection'});
    const product = name => page.selectOption('#comparison-scope', JSON.stringify(['CPC-A', name]));
    const blocked = async () => assert.ok(await wlm.isDisabled() && await jobs.isDisabled());

    for (const kind of ['wlm', 'job']) {
      const dir = join(work, kind);
      const inputs = JSON.parse(python('-c', `
import json, sys
from pathlib import Path
from test_saved_month_comparison import publish, compare, JAN, FEB
from examples.make_monthly_${kind === 'wlm' ? 'wlm_contributors' : 'job_peak'}_demo import write_inputs
root = Path(sys.argv[1])
files = write_inputs(root)
db = root / 'catalog.sqlite'
for month in (JAN, FEB):
    publish(db, month, files)
compare(db, root / 'comparison.html')
print(json.dumps(list(map(str, files))))
`, dir));
      const [binary, model, map, activity] = inputs;
      await page.setContent(readFileSync(join(dir,'comparison.html'), 'utf8'));
      await product(null);
      await blocked();
      await product('DEMO-PRODUCT');
      await page.getByText('Compare LPARs by hour').click();
      assert.ok(await jobs.isDisabled() && await wlm.isEnabled());
      assert.match(await page.locator('#selection-status').textContent(), /windows overlap/);

      async function download(button, before, after, reverse=false) {
        const [file] = await Promise.all([page.waitForEvent('download'), button.click()]);
        const report = button === wlm ? 'monthly-wlm-contributors' : 'monthly-job-peak-comparison';
        const path = join(dir, file.suggestedFilename());
        await file.saveAs(path);
        assert.deepEqual(JSON.parse(readFileSync(path, 'utf8')), {
          schema:'workbench-' + report + '-v1', cpc:'CPC-A', product:'DEMO-PRODUCT',
          reference_usage_month:reverse ? feb : jan, compared_usage_month:reverse ? jan : feb,
          reference_peak_hour:before, compared_peak_hour:after
        });
        return {path, report};
      }
      function replay({path, report}) {
        const zip = join(dir, 'analysis.zip');
        python('cost_analyzer.py', binary, '--model', model, '--map', map, '--activity', activity,
          ...(kind === 'job' ? ['--peak-jobs'] : []), '--' + report, path, '--out', zip);
        return JSON.parse(python('-c',
          'import sys,zipfile; print(zipfile.ZipFile(sys.argv[1]).read(sys.argv[2]).decode())',
          zip, report + '.json'));
      }
      const batch = data => data.rows.find(row => row.workload === 'BATCH').reference.gp_seconds;
      if (kind === 'wlm') assert.equal(batch(replay(await download(wlm, early, first))), '120');
      await page.selectOption('#reference-hour', late);
      assert.ok(await jobs.isDisabled());
      await page.selectOption('#compared-hour', last);
      if (kind === 'wlm') {
        assert.equal(batch(replay(await download(wlm, late, last))), '84');
      } else {
        const result = replay(await download(jobs, late, last));
        const alpha = result.partitions.find(row => row.lpar === 'ALPHA');
        assert.deepEqual(['reference','compared','change'].map(k => alpha[k].cpt_plus_cps_seconds),
          ['164','78','-86']);
      }
      await page.selectOption('#reference-month', feb);
      await blocked();
      await page.selectOption('#compared-month', jan);
      assert.ok(await jobs.isDisabled());
      await page.selectOption('#reference-hour', last);
      await download(jobs, last, early, true);
      await product('DEMO-CHANGED-SCOPE');
      await blocked();
    }
    assert.deepEqual(errors, []);
    console.log('Catalog peak selection downloads and CLI replay passed.');
  } finally {
    await browser?.close();
    rmSync(work, {recursive:true, force:true});
  }
})().catch(error => {console.error(error); process.exitCode=1;});
