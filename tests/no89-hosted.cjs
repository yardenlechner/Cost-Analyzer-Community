/* Local full-browser acceptance for Model Builder NO89 paste/upload, ZIP and demo. */
const assert=require('node:assert/strict');
const {chromium}=require('playwright');
const {spawn,execFileSync}=require('node:child_process');
const {resolve}=require('node:path');
const crypto=require('node:crypto');

const project=resolve(__dirname,'..');
const sample=(name)=>resolve(project,'examples',name);
const exact=Buffer.from('\ufeff\r\nno89 5697-wsz=ab37:lpar1\r\n','utf8');
const paste='\nno89 5697-wsz=ab37:lpar1\n';

async function report(frame) {
  const audit=frame.locator('#no89-import');
  await audit.locator('summary').click();
  assert.deepEqual(await audit.locator('tbody td').allTextContents(), ['2','5697-WSZ','DEMO-DECLARED','CPC-A / DEMOA1']);
  assert.match(await audit.textContent(),/still require mapped, complete 89-1 recording coverage/);
  await frame.locator('[data-view="monthly"]').click();
  const row=frame.locator('#monthReport tbody tr').filter({hasText:/CPC-A.*DEMO-DECLARED/});
  await row.waitFor({state:'visible'});
  assert.match(await row.textContent(),/100 \[1\]/);
  await frame.locator('#monthCpcs input[value="CPC-B"]').check();
  const other=frame.locator('#monthReport tbody tr').filter({hasText:/CPC-B.*DEMO-DECLARED/});
  assert.match(await other.textContent(),/0 \[4\]/);
}

(async()=>{
  const server=spawn('python3',['-m','http.server','0','--bind','127.0.0.1'],
                     {cwd:project,env:{...process.env,PYTHONUNBUFFERED:'1'}});
  let browser;
  try {
    const port=await new Promise((resolve,reject)=>{
      const timeout=setTimeout(()=>reject(new Error('Local server did not start')),5000);
      server.stdout.on('data',buf=>{const match=String(buf).match(/port ([0-9]+)/);if(match){clearTimeout(timeout);resolve(match[1]);}});
      server.on('error',reject);
    });
    browser=await chromium.launch({executablePath:process.env.COST_ANALYZER_NO89_CHROMIUM,
                                  headless:true,args:['--no-proxy-server']});
    const page=await browser.newPage({acceptDownloads:true});
    const origin='http://127.0.0.1:'+port;
    await page.goto(origin+'/SMF-Workbench.html');
    await page.locator('#files').setInputFiles([sample('synthetic70.rdw'),sample('evidence89.rdw')]);
    await page.locator('#results').waitFor({state:'visible'});
    await page.locator('#advanced > summary').click();
    await page.locator('#model').setInputFiles(sample('no89-command-model.json'));
    await page.locator('input[name="mapping"]').setInputFiles(sample('synthetic70-map.csv'));
    await page.locator('#no89-text').fill(paste);
    await page.locator('#no89-file').setInputFiles({name:'no89.txt',mimeType:'text/plain',buffer:exact});
    await page.locator('#run-full').click();
    await page.getByText(/Choose the NO89 file/).waitFor();
    assert.equal(await page.locator('#full-links iframe').count(),0);

    async function verify(expected) {
      const old=page.locator('#full-links a[download="report.zip"]');
      const url=await old.count()?await old.getAttribute('href'):null;
      await page.locator('#run-full').click();
      await page.waitForFunction(previous=>{
        const link=document.querySelector('#full-links a[download="report.zip"]');
        return link&&link.href!==previous;
      },url,{timeout:45000});
      await page.locator('#full-links iframe[data-loaded="summary.html"]').waitFor({timeout:45000});
      await report(page.frameLocator('#full-links iframe'));
      const next=page.waitForEvent('download');
      await page.locator('#full-links a[download="report.zip"]').click();
      const path=await (await next).path();
      const extract=(member)=>execFileSync('unzip',['-p',path,member]);
      assert.deepEqual(extract('no89-commands.txt'),expected);
      assert.equal(JSON.parse(extract('input-digests.json')).no89_commands_sha256,
                   crypto.createHash('sha256').update(expected).digest('hex'));
      assert.equal(JSON.parse(extract('no89-import.json')).source_lines[0].line,2);
      return extract('capacity.json');
    }
    await page.locator('#no89-text').fill('');
    const upload=await verify(exact);
    await page.locator('#no89-file').setInputFiles([]);
    await page.locator('#no89-text').fill(paste);
    const pasted=await verify(Buffer.from(paste,'utf8'));
    assert.deepEqual(upload,pasted);
    await page.locator('#no89-text').fill('NO89 5697-WSZ=BAD1:LPAR1');
    await page.locator('#run-full').click();
    await page.getByText(/NO89 commands line 1: no explicit mapping/).waitFor();
    assert.equal(await page.locator('#full-links iframe').count(),0);
    await page.goto(origin+'/Start.html#no89-summary');
    const demo=page.frameLocator('#no89-summary');
    assert.match(await demo.locator('#no89-import').textContent(),/CPC-A \/ DEMOA1/);
    console.log('Hosted NO89 file/paste, validation, scoped report, exact ZIP and offline demo all passed.');
  }finally{
    await browser?.close();
    server.kill();
  }
})().catch(err=>{console.error(err);process.exitCode=1;});
