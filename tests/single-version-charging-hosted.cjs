/* Native browser upload, bound edit, saved state and portable SVC audit downloads. */
const assert=require('node:assert/strict');
const {chromium}=require('playwright');
const {spawn,execFileSync}=require('node:child_process');
const {mkdtempSync,readFileSync,writeFileSync,rmSync}=require('node:fs');
const {tmpdir}=require('node:os');
const {join,resolve}=require('node:path');

const project=resolve(__dirname,'..');
const sample=name=>join(project,'examples',name);
const names=['svc-terms.json','svc-audit.csv','svc-audit.json','svc-edit-input.json'];
const member=(zip,name)=>execFileSync('unzip',['-p',zip,name]);

(async()=>{
  const work=mkdtempSync(join(tmpdir(),'ca-svc-hosted-'));
  const local=name=>join(work,name);
  const ev={...process.env,PYTHONDONTWRITEBYTECODE:'1'};
  const python=args=>execFileSync('python3',args,{cwd:project,env:ev});
  let server,browser;
  try {
    python(['examples/make_usage_period_demo.py', work, '--mvm-audit']);
    const source=[local('usage-period70.rdw'),local('usage-period89.rdw')], model=local('usage-period-model.json'),
      map=sample('synthetic70-map.csv'), prior=sample('svc-prior-terms.json'), link=sample('svc-link.json'), clear=sample('svc-clear.json');
    const cli=(terms,edit,output)=>python(['cost_analyzer.py',...source,'--model',model,'--map',map,
      '--svc-terms',terms,'--svc-edit',edit,'--out',output]);
    const linked=local('linked.zip'), cleared=local('cleared.zip'), saved=local('svc-terms.json');
    cli(prior,link,linked);
    writeFileSync(saved,member(linked,'svc-terms.json'));
    cli(saved,clear,cleared);
    server=spawn('python3',['-m','http.server','0','--bind','127.0.0.1'],{cwd:project,env:{...ev,PYTHONUNBUFFERED:'1'}});
    const port=await new Promise((accept,reject)=>{
      const timeout=setTimeout(()=>reject(Error('HTTP server did not start')),8000);
      server.stdout.on('data',data=>{
        const match=String(data).match(/port (\d+)/);
        if(match){clearTimeout(timeout);accept(match[1]);}
      });
      server.on('error',reject);
    });
    browser=await chromium.launch({executablePath:process.env.COST_ANALYZER_SVC_CHROMIUM,headless:true,args:['--no-proxy-server']});
    const context=await browser.newContext({acceptDownloads:true});
    const page=await context.newPage();
    const frame=page.frameLocator('#full-links iframe');
    const reportPage=name=>page.locator(`#full-links iframe[data-loaded="${name}"]`);
    const input=name=>page.locator(`#full-form input[name="${name}"]`);
    async function download(page, anchor, name) {
      const pending=page.waitForEvent('download',{timeout:8000});
      await anchor.click();
      const file=await pending;
      assert.equal(file.suggestedFilename(),name);
      return file.path();
    }
    async function verify(page, frame, output, action) {
      await frame.getByRole('heading',{name:'Single Version Charging declarations'}).waitFor();
      assert.match(await frame.locator('#svc-action').textContent(),new RegExp(action==='clear'?'Cleared':'Linked'));
      const picker=frame.locator('#svc-month'), row=frame.locator('#svc-rows tbody tr:visible');
      assert.equal(await picker.inputValue(),'2024-01');
      assert.deepEqual((await row.locator('td').allTextContents()).slice(6,10),
        action==='clear'?['During','Linked','Not linked','Cleared']:['During','Not linked','Linked','Linked']);
      await picker.selectOption('2024-02');
      assert.match(await row.locator('td').nth(1).textContent(),/2024-02-02/);
      assert.deepEqual((await row.locator('td').allTextContents()).slice(6,10),['After','Not linked','Not linked','Unchanged']);
      await picker.selectOption('2024-03');
      assert.deepEqual((await row.locator('td').allTextContents()).slice(6,10),['After','Linked','Linked','Unchanged']);
      const exports={};
      for(const name of names){
        const path=await download(page,frame.locator(`a[download="${name}"]`),name);
        exports[name]=readFileSync(path);
        assert.deepEqual(exports[name],member(output,name));
      }
      return exports;
    }
    async function run() {
      const selector='#full-links a[download="report.zip"]';
      const old=await page.locator(selector).evaluateAll(nodes=>nodes[0]?.getAttribute('href')??null);
      await page.locator('#run-full').click();
      await page.waitForFunction(([selector,old])=>{
        const url=document.querySelector(selector)?.getAttribute('href');
        return url&&url!==old;
      },[selector,old],{timeout:45000});
      await reportPage('summary.html').waitFor();
      await frame.locator('a[href="svc-audit.html"]').click();
      await reportPage('svc-audit.html').waitFor();
    }
    function upload(field,name,buffer) {
      return input(field).setInputFiles({name,mimeType:'application/json',buffer});
    }
    await page.goto('http://127.0.0.1:'+port+'/SMF-Workbench.html');
    await page.locator('#files').setInputFiles(source);
    await page.locator('#results').waitFor({state:'visible'});
    await page.locator('#advanced > summary').click();
    for(const [name,path] of Object.entries({model,mapping:map,svc_terms:prior,svc_edit:link})){await input(name).setInputFiles(path);}
    await run();
    const exported=await verify(page,frame,linked,'link');
    const archive=await download(page,page.locator('#full-links a[download="report.zip"]'),'report.zip');
    for(const name of names){assert.deepEqual(member(archive,name),member(linked,name));}
    await upload('svc_edit','svc-edit-input.json',exported['svc-edit-input.json']);
    await run();
    assert.match(await frame.locator('#svc-action').textContent(),/Linked/);
    await upload('svc_terms','svc-terms.json',exported['svc-terms.json']);
    await input('svc_edit').setInputFiles([]);
    await run();
    assert.match(await frame.locator('#svc-action').textContent(),/No edit/);
    assert.equal(await frame.locator('a[download="svc-edit-input.json"]').count(),0);
    assert.deepEqual((await frame.locator('#svc-rows tbody tr:visible td').allTextContents()).slice(7,10),
      ['Linked','Linked','Unchanged']);
    await input('svc_edit').setInputFiles(clear);
    await run();
    const removed=await verify(page,frame,cleared,'clear');
    await upload('svc_terms','svc-terms.json',removed['svc-terms.json']);
    await page.locator('#run-full').click();
    await page.waitForFunction(()=>document.getElementById('full-status').textContent.includes('SVC clear must match'));
    assert.equal(await page.locator('#full-links a[download="report.zip"]').count(),0);

    await context.setOffline(true);
    const offline=await context.newPage();
    await offline.setContent(readFileSync(join(project,'Start.html'),'utf8'),{waitUntil:'domcontentloaded'});
    for(const [action,zip] of [['link',linked],['clear',cleared]]){
      const id=`svc-${action}-svc-audit`;
      await offline.locator(`nav a[href="#${id}"]`).click();
      const view=offline.frameLocator('#'+id);
      await verify(offline,view,zip,action);
      await view.getByRole('link',{name:'Capacity report'}).click();
      await offline.locator('#mvm-usage-summary').waitFor({state:'visible'});
    }
    console.log('Hosted and portable SVC link/clear, saved-state and bound replay, rejected stale clear, and exact downloads passed.');
  } finally {
    await browser?.close();
    server?.kill();
    rmSync(work,{recursive:true,force:true});
  }
})().catch(error=>{console.error(error);process.exitCode=1;});
