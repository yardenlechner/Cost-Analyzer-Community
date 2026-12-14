/* Generate real catalog saves, then compare them in a network-disabled browser. */
const assert = require('node:assert/strict');
const {chromium} = require('playwright');
const {execFileSync} = require('node:child_process');
const {mkdtempSync, readFileSync, rmSync} = require('node:fs');
const {tmpdir} = require('node:os');
const {join, resolve} = require('node:path');

const root = resolve(__dirname,'..');
const work = mkdtempSync(join(tmpdir(),'saved-month-compare-'));
const scope = (cpc,product=null) => JSON.stringify([cpc,product]);

(async () => {
  let browser;
  try {
    execFileSync(process.env.COST_ANALYZER_TEST_PYTHON || 'python3', ['-B','-c',
      'import sys; from pathlib import Path; from test_saved_month_comparison import prepare_browser_cases; prepare_browser_cases(Path(sys.argv[1]))', work], {cwd:root,
      env:{...process.env,TMPDIR:work,PYTHONDONTWRITEBYTECODE:'1'}});
    browser = await chromium.launch({executablePath:process.env.COST_ANALYZER_TEST_BROWSER,headless:true,args:['--no-proxy-server']});
    const context = await browser.newContext({offline:true});
    const page = await context.newPage();
    const requests = [], errors = [];
    page.on('request', request => requests.push(request.url()));
    page.on('pageerror', error => errors.push(String(error)));
    async function load(caseName) {
      await page.setContent(readFileSync(join(work,caseName+'.html'),'utf8'),{waitUntil:'domcontentloaded'});
      await page.getByRole('heading',{name:'Compare saved usage months',exact:true}).waitFor();
    }
    const values = async id => await page.locator(`#${id} td`).allTextContents();
    const select = async (cpc, product) => page.getByLabel('CPC and product',{exact:true}).selectOption(scope(cpc,product));
    const contributors = () => page.locator('#contributor-rows tr').evaluateAll(rows =>
      rows.map(row => [...row.cells].map(cell => cell.textContent)));
    const noChanges = async pattern => {
      assert.ok(await page.locator("#wlm-selection").isDisabled());
      assert.ok(await page.locator("#job-selection").isDisabled());
      assert.match(await page.locator('#contributor-status').textContent(),pattern);
      assert.ok((await contributors()).every(row => row[3] === '—'));
    };
    async function withheld(caseName,cpc,product,pattern) {
      await load(caseName);
      await select(cpc,product);
      assert.equal((await values('first-peak'))[2],'—');
      assert.equal(await page.getByRole('status').textContent(),'Change withheld.');
      assert.match(await page.locator('#comparison-reasons').textContent(),pattern);
      await noChanges(pattern);
    }
    await load('compatible');
    assert.deepEqual(await values('first-peak'),['100.0','120','+20']);
    assert.match((await values('usage-window'))[0],/2024-01-02T00:00:00\n2024-02-02T00:00:00/);
    assert.deepEqual((await values('first-ties')).slice(0,2),['2024-02-01T22:00:00\n2024-02-01T23:00:00','2024-02-02T00:00:00\n2024-03-01T23:00:00']);
    assert.match((await values('coverage'))[0],/744\/744/);
    assert.match((await values('coverage'))[1],/696\/696/);
    assert.deepEqual((await values('billing-month')).slice(0,2),['2024-04','2024-05']);
    await select('CPC-A','DEMO-PRODUCT');
    assert.deepEqual(await values('first-peak'),['100.0','120','+20']);
    await page.setViewportSize({width:360,height:740});
    await page.locator('#first-peak a').click();
    assert.ok(await page.locator('#contributors').evaluate(el => el.matches(':target') &&
      document.documentElement.scrollWidth <= innerWidth));
    assert.deepEqual(await contributors(),[
      ['ALPHA','70.5','40','-30.5'],['BETA','29.5','80','+50.5'],['SPARE','0','0','0']]);
    await page.selectOption('#reference-hour','2024-02-01T23:00:00');
    assert.deepEqual((await contributors())[0],['ALPHA','60','40','-20']);
    await page.selectOption('#compared-hour','2024-03-01T23:00:00');
    assert.deepEqual(await contributors(),[
      ['ALPHA','60','60','0'],['BETA','40','60','+20'],['SPARE','0','0','0']]);
    await select('CPC-B',null);
    assert.deepEqual(await contributors(),[['REMOTE','90','99','+9']]);
    assert.deepEqual(await values('first-peak'),['90','99','+9']);
    await page.getByLabel('Reference usage month',{exact:true}).selectOption('2024-02');
    assert.match(await page.locator('#comparison-reasons').textContent(),/different saved usage months/);
    await page.getByLabel('Compared usage month',{exact:true}).selectOption('2024-01');
    assert.deepEqual(await values('first-peak'),['99','90','-9']);
    await select('CPC-A','DEMO-PRODUCT');
    assert.deepEqual(await contributors(),[
      ['ALPHA','40','70.5','+30.5'],['BETA','80','29.5','-50.5'],['SPARE','0','0','0']]);
    await select('CPC-A','DEMO-CHANGED-SCOPE');
    await noChanges(/Left eligible scope.*SPARE/);
    assert.deepEqual((await contributors())[2],['SPARE','0','Inactive','—']);
    await withheld('compatible','CPC-A','DEMO-CHANGED-SCOPE',/Eligible product LPAR rosters differ/);
    await noChanges(/Joined eligible scope.*SPARE/);
    assert.deepEqual((await contributors())[2],['SPARE','Inactive','0','—']);
    await load('excluded');
    await select('CPC-A','DEMO-PRODUCT');
    assert.equal((await values('first-peak'))[2],'+20');
    await noChanges(/EXCLUDE89 differs at the selected hours/);
    assert.deepEqual((await contributors())[2],['SPARE','Excluded (EXCLUDE89)','0','—']);
    await page.selectOption('#compared-hour','2024-03-01T23:00:00');
    assert.deepEqual(await contributors(),[
      ['ALPHA','70.5','60','-10.5'],['BETA','29.5','60','+30.5'],
      ['SPARE','Excluded (EXCLUDE89)','Excluded (EXCLUDE89)','—']]);
    await withheld('missing','CPC-A','DEMO-PRODUCT',/Monthly coverage is incomplete/);
    assert.match((await values('coverage'))[1],/695\/696/);
    await withheld('dst','CPC-A',null,/conflicting site-local and UTC writer clocks/);
    await select('CPC-B',null);
    assert.deepEqual(await values('first-peak'),['90','99','+9']);
    await withheld('offset','CPC-A',null,/saved site UTC offsets differ/);
    assert.deepEqual((await values('utc-offset')).slice(0,2),['UTC+02:00','UTC+01:00']);
    await withheld('identity','CPC-A',null,/conflicting native CPC or LPAR identities/);
    await withheld('slot','CPC-A',null,/Recorded native CPC or LPAR identities differ/);
    await withheld('calendar','CPC-A',null,/Usage-period policies differ/);
    assert.match((await values('usage-window'))[1],/^2024-02-01T00:00:00/);
    assert.deepEqual(requests,[]);
    assert.deepEqual(errors,[]);
    console.log('Saved usage selection, ties, exact deltas, policy/clock/identity/coverage gates and offline operation passed.');
  } finally {
    await browser?.close();
    rmSync(work,{recursive:true,force:true});
  }
})().catch(error => {console.error(error);process.exitCode=1;});
