/* Exercise the packaged validator from the normal Studio entry point. */
const assert = require('node:assert/strict');
const {execFileSync, spawn} = require('node:child_process');
const {mkdtempSync, readFileSync, rmSync} = require('node:fs');
const {tmpdir} = require('node:os');
const {join, resolve} = require('node:path');
const {chromium} = require('playwright');

const project = resolve(__dirname, '..');
const python = process.env.COST_ANALYZER_TEST_PYTHON || 'python3';
const run = (...args) => execFileSync(python, args, {cwd: project});
const root = mkdtempSync(join(tmpdir(), 'validation-test-'));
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
    const errors = [], downloads = [];
    page.on("pageerror", e => errors.push(e.message));
    page.on("console", msg => { if (/PRIVATE_MARK|CPC-A|DM01/.test(msg.text())) errors.push("Private console data"); });
    page.on("download", d => downloads.push(d.suggestedFilename()));
    await page.context().route("**/*", route => {
      const request = route.request(), url = new URL(request.url());
      if (url.origin === origin && request.method() === "GET" && !url.search && !request.postData()
          && !/PRIVATE_MARK|CPC-A|DM01/.test(url.pathname)) return route.continue();
      errors.push("Unexpected request");
      return route.abort();
    });
    const at = id => page.locator("#validation-" + id);
    const fixture = name => join(project, "examples", name);
    const capture = page.locator("#smf-files");
    const enter = async phone => {
      await page.goto(origin + "/");
      const studio = page.locator("#studio");
      if (phone) await studio.locator('[data-act="toggle"][aria-label="More"]').click();
      await studio.locator('#rail [data-act="validation"]').click();
      await at("demo").waitFor();
      assert.equal(await page.locator("#validation").evaluate(el => el.open), true);
    };
    const check = async mode => {
      await at(mode).click();
      await page.waitForFunction(() => document.querySelector("#validation-cancel").hidden, null, {timeout: 90000});
      assert.ok(await at("result").isVisible(), await at("status").innerText());
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      const data = JSON.parse(await at("preview").locator("pre").textContent());
      assert.deepEqual(Object.keys(data), ["schema", "checks"]);
      assert.equal(data.schema, "site-diagnostics-v1");
      for (const row of data.checks) assert.deepEqual(Object.keys(row), ["code", "status"]);
      const statuses = Object.fromEntries(data.checks.map(row => [row.code, row.status]));
      assert.equal(statuses.VALIDATION_RUN, "PASS", await at("checks").textContent());
      assert.equal(data.checks[0].code, "VALIDATION_RUN");
      const headings = await at("checks").locator("summary").allTextContents();
      const order = ["FAIL", "WARNING", "NOT_TESTED", "PASS"];
      const expected = order.flatMap(status => data.checks.filter(row => row.status === status));
      for (const [i, {code, status}] of expected.entries()) {
        const name = code === "VALIDATION_RUN" ? "Engine execution (VALIDATION_RUN)" : code.replaceAll("_", " ");
        assert.ok(headings[i].startsWith(status + " " + name), headings[i]);
      }
      const first = at("checks").locator("details").first();
      assert.equal(await at("checks").locator("details[open]").count(), 1);
      assert.match(await first.innerText(), /Evidence.*Next step/s);
      if (mode === "demo") assert.equal(headings[0], "WARNING MODEL COVERAGE");
      if (mode === "basic") assert.equal(headings[0], "FAIL RDW BOUNDARIES");
      return statuses;
    };
    const download = async id => {
      const [d] = await Promise.all([page.waitForEvent("download"), at(id).click()]);
      return readFileSync(await d.path(), "utf8");
    };
    await enter(false);
    const bytes = readFileSync(fixture("synthetic70.rdw"));
    await capture.setInputFiles({name: "PRIVATE_MARK.rdw", mimeType: "application/octet-stream", buffer: bytes.subarray(0,-1)});
    await at("demo").click();
    await at("cancel").click();
    assert.match(await at("status").innerText(), /canceled/);
    const demo = await check("demo");
    assert.equal(demo.MONTHLY_PEAKS, "PASS");
    assert.equal(demo.EXTERNAL_REFERENCE, "NOT_TESTED");
    assert.equal(await capture.evaluate(el => el.files[0].name), "PRIVATE_MARK.rdw");
    assert.match(await at("metrics").textContent(), /CPC-A/);
    await at("full").click();
    assert.match(await at("status").innerText(), /requires a site model/);
    assert.equal(await at("result").isVisible(), false);
    const broken = await check("basic");
    assert.equal(broken.RDW_BOUNDARIES, "FAIL");
    assert.equal(broken.MODEL_BUILD, "NOT_TESTED");
    assert.match(await at("checks").innerText(), /offset/);
    await capture.setInputFiles([fixture("synthetic70.rdw"), fixture("evidence89.rdw")]);
    assert.equal(await at("checks").textContent(), "");
    await at("site").click();
    for (const [key, name] of [["mapping","synthetic70-map.csv"],["model","mvm-model.json"]])
      await page.locator('#analysis-form input[name="' + key + '"]').setInputFiles(fixture(name));
    assert.equal((await check("full")).MONTHLY_PEAKS, "PASS");
    assert.deepEqual(downloads, []);
    assert.equal(await at("export").isVisible(), false);
    await at("preview").locator("summary").click();
    const body = await download("export");
    assert.equal(body, await at("preview").locator("pre").textContent());
    assert.doesNotMatch(body, /PRIVATE_MARK|DM01|CPC-A|155|2025/);
    const privateReport = await download("private");
    assert.match(privateReport, /CPC-A/);
    assert.deepEqual(JSON.parse(privateReport).checks.map(row => row.code), JSON.parse(body).checks.map(row => row.code));
    await at("reference").setInputFiles(fixture("mvm-model.json"));
    assert.equal(await at("preview").locator("pre").textContent(), "");
    assert.equal((await check("full")).MONTHLY_REFERENCE, "FAIL");
    await at("reference").setInputFiles([]);
    assert.equal(await at("result").isVisible(), false);
    await at("full").click();
    await page.locator("#clear-session").click();
    assert.equal(await at("cancel").isVisible(), false);
    assert.equal(await at("reference").inputValue(), "");
    await page.setViewportSize({width:390, height:844});
    await enter(true);
    assert.equal((await check("demo")).MONTHLY_PEAKS, "PASS");
    await capture.setInputFiles({name: "short.rdw", mimeType: "application/octet-stream", buffer: bytes.subarray(0,-1)});
    assert.equal((await check("basic")).RDW_BOUNDARIES, "FAIL");
    await page.locator("#clear-session").click();
    assert.equal(await at("metrics").locator("pre").textContent(), "");
    await page.goto("about:blank");
    await page.goto(origin + "/#validation");
    await at("demo").waitFor();
    assert.equal(await page.locator("#validation").evaluate(el => el.open), true);
    assert.equal(await page.locator("#breadcrumb").innerText(), "Analyze files");
    assert.deepEqual(errors, []);
    console.log("Validation center passed on desktop and phone");
  } finally {
    await browser?.close();
    server?.kill();
    rmSync(root, {recursive:true, force:true});
  }
})().catch(error => {console.error(error); process.exitCode = 1;});
