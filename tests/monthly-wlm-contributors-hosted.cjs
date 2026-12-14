/* Real hosted WLM comparison and lightweight portable tie-selection preview. */
const assert=require('node:assert/strict');
const {chromium}=require('playwright');
const {spawn,execFileSync}=require('node:child_process');
const {mkdtempSync,mkdirSync,readFileSync,writeFileSync,rmSync}=require('node:fs');
const {tmpdir}=require('node:os');
const {join,resolve}=require('node:path');

const project=resolve(__dirname,'..');
const sample=name=>join(project,'examples',name);
const csv='monthly-wlm-contributors.csv', audit='monthly-wlm-contributors.json', selection='monthly-wlm-selection.json';
const member=(out,name)=>execFileSync('unzip',['-p',out,name],{maxBuffer:16*1024*1024});
const python=(args,env)=>execFileSync('python3',args,{cwd:project,env});

(async()=>{
  const work=mkdtempSync(join(tmpdir(),'ca-wlm-hosted-'));
  const env={...process.env,PYTHONDONTWRITEBYTECODE:'1'};
  const local=name=>join(work,name);
  let server,browser;
  try {
    const inputFor=path=>({
      capture:join(path,'monthly-wlm-capture.rdw'),model:join(path,'contributors-model.json'),
      mapping:join(path,'contributors-map.csv'),activity:join(path,'contributors-activity.csv')
    });
    function runCli(context,select,out) {
      python(['cost_analyzer.py',context.capture,'--model',context.model,'--map',context.mapping,'--activity',context.activity,
        '--monthly-wlm-contributors',select,'--out',out],env);
    }
    python(['examples/make_monthly_wlm_contributors_demo.py',work],env);
    const initial=local('initial.zip'), source=inputFor(work), sourceSelection=sample(selection);
    runCli(source,sourceSelection,initial);
    const offlineFolder=local('offline');
    mkdirSync(offlineFolder);
    python(['-c','import sys; from pathlib import Path; from examples.make_monthly_wlm_contributors_demo import write_inputs; write_inputs(Path(sys.argv[1]),exclude_spare=False)',
      offlineFolder],env);
    const portable=local('portable.zip');
    runCli(inputFor(offlineFolder),sourceSelection,portable);
    server=spawn('python3',['-m','http.server','0','--bind','127.0.0.1'],{cwd:project,env:{...env,PYTHONUNBUFFERED:'1'}});
    const port=await new Promise((accept,reject)=>{
      const timeout=setTimeout(()=>reject(Error('HTTP server did not start')),8000);
      server.stdout.on('data',data=>{
        const match=String(data).match(/port (\d+)/);
        if(match){clearTimeout(timeout);accept(match[1]);}
      });
      server.on('error',reject);
    });
    browser=await chromium.launch({executablePath:process.env.COST_ANALYZER_WLM_CHROMIUM,headless:true,args:['--no-proxy-server']});
    const context=await browser.newContext({acceptDownloads:true}), page=await context.newPage();
    const frame=page.frameLocator('#full-links iframe');
    const input=name=>page.locator(`#full-form input[name="${name}"]`);
    async function download(page,link,name) {
      const waiting=page.waitForEvent('download',{timeout:10000});
      await link.click();
      const artifact=await waiting;
      assert.equal(artifact.suggestedFilename(),name);
      return await artifact.path();
    }
    async function check(page,view,zip,facts) {
      await view.getByRole('heading',{name:'Monthly WLM workload contributors',exact:true}).waitFor();
      assert.match(await view.locator('#wlm-comparison-status').textContent(),/Comparable captured contributions/);
      const rows=view.locator('#wlm-grid tbody tr');
      assert.equal(await rows.count(),3);
      assert.deepEqual((await rows.first().locator('td').allTextContents()).filter((_,i)=>[2,7,10].includes(i)),facts);
      for(const name of [csv,audit]){
        const contents=readFileSync(await download(page,view.locator(`a[download="${name}"]`),name));
        assert.deepEqual(contents,member(zip,name));
      }
      await view.locator('#wlm-filter').selectOption('1');
      assert.match(await view.locator('#wlm-grid tbody tr:visible').textContent(),/ONLINE/);
      const selected=readFileSync(await download(page,view.locator('#wlm-csv'),csv),'utf8');
      const expected=member(zip,csv).toString('utf8').split('\r\n');
      assert.equal(selected,expected[0]+'\r\n'+expected[2]+'\r\n');
    }
    async function run() {
      const selector='#full-links a[download="report.zip"]';
      const previous=await page.locator(selector).evaluateAll(values=>values[0]?.getAttribute('href')??null);
      await page.locator('#run-full').click();
      await page.waitForFunction(([selector,previous])=>{
        const current=document.querySelector(selector)?.getAttribute('href');
        return current&&current!==previous;
      },[selector,previous],{timeout:90000});
      await page.locator('#full-links iframe[data-loaded="summary.html"]').waitFor();
      await frame.getByRole('link',{name:/Monthly WLM workload contributors/}).click();
      await page.locator('#full-links iframe[data-loaded="monthly-wlm-contributors.html"]').waitFor();
    }
    await page.goto('http://127.0.0.1:'+port+'/SMF-Workbench.html');
    await page.locator('#files').setInputFiles(source.capture);
    await page.locator('#results').waitFor({state:'visible'});
    await page.locator('#advanced > summary').click();
    for(const [name,path] of Object.entries({model:source.model,mapping:source.mapping,activity:source.activity,monthly_wlm_contributors:sourceSelection}))
      await input(name).setInputFiles(path);
    await run();
    await check(page,frame,initial,['120','48','-72']);
    const zip=await download(page,page.locator('#full-links a[download="report.zip"]'),'report.zip');
    for(const name of [csv,audit,selection,'capacity.json'])assert.deepEqual(member(zip,name),member(initial,name));
    assert.deepEqual(await frame.locator('#wlm-reference-tie option').allTextContents(),['2024-02-01T22:00:00','2024-02-01T23:00:00']);
    await frame.locator('#wlm-reference-tie').selectOption('2024-02-01T23:00:00');
    await frame.locator('#wlm-compared-tie').selectOption('2024-03-01T23:00:00');
    const changed=readFileSync(await download(page,frame.locator('#wlm-revised'),selection));
    const alternate=local('alternate.zip'), chosen=local(selection);
    writeFileSync(chosen,changed);
    runCli(source,chosen,alternate);
    await input('monthly_wlm_contributors').setInputFiles(chosen);
    await run();
    await check(page,frame,alternate,['84','16','-68']);

    await context.setOffline(true);
    const offline=await context.newPage();
    await offline.setContent(readFileSync(join(project,'Start.html'),'utf8'),{waitUntil:'domcontentloaded'});
    await offline.locator('nav a[href="#monthly-wlm-contributors"]').click();
    const demo=offline.frameLocator('#monthly-wlm-contributors');
    await check(offline,demo,portable,['120','48','-72']);
    await demo.getByRole('link',{name:'Capacity report'}).click();
    await offline.locator('#monthly-contributors-summary').waitFor({state:'visible'});
    console.log('Hosted monthly WLM ties and replay, exact scoped CSV/JSON and portable shared Capacity passed.');
  } finally {
    await browser?.close();
    server?.kill();
    rmSync(work,{recursive:true,force:true});
  }
})().catch(error=>{console.error(error);process.exitCode=1;});
